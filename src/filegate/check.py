"""Runs a contract against one file."""
from __future__ import annotations

import csv
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from statistics import median

from .contract import NUMERIC, Contract, ContractError
from .readers import read

EXAMPLES = 5  # issues kept per rule and column; the rest are only counted


@dataclass
class Issue:
    rule: str
    message: str
    column: str | None = None
    line: int | None = None
    level: str = "error"


@dataclass
class Report:
    issues: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    rows: int = 0
    totals: dict = field(default_factory=dict)
    period: str | None = None
    fingerprint: str = ""

    def add(self, rule, message, column=None, line=None, level="error"):
        seen = self.counts.get((rule, column), 0)
        self.counts[rule, column] = seen + 1
        if seen < EXAMPLES:
            self.issues.append(Issue(rule, message, column, line, level))

    def failed(self, strict=False):
        return any(strict or i.level == "error" for i in self.issues)


def parse_number(text, contract):
    if contract.thousands:
        text = text.replace(contract.thousands, "")
    if contract.decimal != ".":
        if "." in text:
            raise ValueError
        text = text.replace(contract.decimal, ".")
    if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?", text, re.ASCII):
        raise ValueError
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError from None


def _reference(contract, column):
    """Allowed codes from another CSV file, written as path.csv:column."""
    name, _, header = column.reference.rpartition(":")
    try:
        with open(contract.folder / name, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if header not in (reader.fieldnames or []):
                raise ContractError(f"columns.{column.name}: {name} has no column {header}")
            return {r[header] for r in reader}
    except OSError as error:
        raise ContractError(f"columns.{column.name}: cannot read reference {name}: {error.strerror}") from None


def _convert(column, text, contract, allowed, fail):
    """Returns the parsed value; None when it is empty or wrong."""
    if not text:
        if column.required:
            fail("empty", "value is empty")
        return None
    if column.type in NUMERIC:
        try:
            value = parse_number(text, contract)
            if column.type == "integer" and value != value.to_integral_value():
                raise ValueError
        except ValueError:
            return fail("type", f"{text!r} is not {'a whole number' if column.type == 'integer' else 'a number'}")
        if column.min is not None and value < column.min:
            fail("range", f"{text} is below {column.min}")
        if column.max is not None and value > column.max:
            fail("range", f"{text} is above {column.max}")
    elif column.type == "date":
        try:
            value = datetime.strptime(text, column.format).date().isoformat()
        except ValueError:
            return fail("type", f"{text!r} does not match {column.format}")
    else:
        value = text
    if column.pattern and not re.fullmatch(column.pattern, text):
        fail("pattern", f"{text!r} does not match {column.pattern}")
    if column.values is not None and text not in {str(v) for v in column.values}:
        fail("values", f"{text!r} is not an allowed value")
    if allowed is not None and text not in allowed:
        fail("reference", f"{text!r} is not in {column.reference}")
    return value


def check(path, contract: Contract, controls=None, tolerance=Decimal(0), history=(), period=None) -> Report:
    report = Report()
    lines = read(path, contract.encoding, contract.delimiter, contract.sheet, contract.decimal)
    header_line, header = next(lines, (1, []))
    header = [h.strip() for h in header]
    for name in sorted({h for h in header if header.count(h) > 1}):
        report.add("header", f"column {name!r} appears more than once", name, header_line)
    for name in contract.columns:
        if name not in header:
            report.add("header", f"column {name!r} is missing", name, header_line)
    if not contract.allow_extra_columns:
        for name in header:
            if name not in contract.columns:
                report.add("header", f"unexpected column {name!r}", name, header_line)
    if report.issues:
        return report  # without a correct header every row would fail

    allowed = {c.name: _reference(contract, c) for c in contract.columns.values() if c.reference}
    positions = [(contract.columns[n], i) for i, n in enumerate(header) if n in contract.columns]
    positions.sort(key=lambda p: p[0].name)  # so that column order does not change the fingerprint
    report.totals = {c.name: Decimal(0) for c, _ in positions if c.type in NUMERIC}
    keys, periods, digest = {}, {}, 0

    for line, cells in lines:
        report.rows += 1
        if len(cells) != len(header):
            report.add("width", f"{len(cells)} cells instead of {len(header)}", line=line)
            continue
        row = {}
        for column, i in positions:
            def fail(rule, message, column=column, line=line):
                report.add(rule, message, column.name, line)
            row[column.name] = _convert(column, cells[i].strip(), contract, allowed.get(column.name), fail)
            if column.type in NUMERIC and row[column.name] is not None:
                report.totals[column.name] += row[column.name]
        if contract.key:
            key = tuple(row[k] for k in contract.key)
            if None not in key:
                if key in keys:
                    report.add("duplicate", f"{' / '.join(map(str, key))} is already on line {keys[key]}", line=line)
                else:
                    keys[key] = line
        if contract.period and row[contract.period] is not None:
            periods.setdefault(row[contract.period], line)
        # A sum of row hashes does not depend on row order and needs no sorting.
        content = "\x1f".join(
            "" if v is None else format(v.normalize(), "f") if isinstance(v, Decimal) else str(v)
            for n, v in row.items() if n != contract.period)
        digest += int.from_bytes(hashlib.sha256(content.encode()).digest(), "big")
    report.fingerprint = f"{digest % 2**256:064x}"

    if report.rows < contract.min_rows:
        report.add("min_rows", f"{report.rows} rows, expected at least {contract.min_rows}")
    if len(periods) > 1:
        report.add("mixed_period", f"several periods in one file: {', '.join(map(str, sorted(periods)))}",
                   contract.period)
    report.period = period or (str(next(iter(periods))) if len(periods) == 1 else None)

    for name, expected in (controls or {}).items():
        if name != "rows" and name not in report.totals:
            raise ContractError(f"control total: {name} is not a numeric column")
        actual = Decimal(report.rows) if name == "rows" else report.totals[name]
        if abs(actual - expected) > abs(expected) * tolerance / 100:
            report.add("control_total", f"file has {actual}, expected {expected}", name)
    _compare(report, contract, history)
    return report


def _compare(report, contract, history):
    others = [h for h in history if h["period"] != report.period]
    if report.rows >= contract.copy_min_rows:
        for h in others:
            if h["fingerprint"] == report.fingerprint and h["rows"] == report.rows:
                report.add("copy", f"same data as {h['period']} ({h['file']})")
    if report.period is None:
        return
    # The median of three periods, so that one unusual month does not become the norm.
    recent = sorted((h for h in others if h["period"] < report.period), key=lambda h: h["period"])[-3:]
    for name, limit in contract.drift.items():
        past = [Decimal(h["rows"] if name == "rows" else h["totals"][name])
                for h in recent if name == "rows" or name in h["totals"]]
        usual = median(past) if past else 0
        if not usual:
            continue
        actual = Decimal(report.rows) if name == "rows" else report.totals[name]
        change = (actual - usual) / abs(usual) * 100
        if abs(change) > limit:
            report.add("drift", f"{name} changed by {change:+.0f}% against recent periods (limit {limit}%)",
                       None if name == "rows" else name, level="warning")
