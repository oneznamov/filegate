from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import __version__, history, infer
from .check import check
from .contract import ContractError, load
from .readers import ReadError


def _control(text):
    name, _, value = text.partition("=")
    try:
        number = Decimal(value)
        if not name or not number.is_finite():
            raise ValueError
    except (InvalidOperation, ValueError):
        raise argparse.ArgumentTypeError(f"{text!r} is not column=number") from None
    return name, number


def _percent(text):
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError("must be zero or more")
    return value


def _parser():
    parser = argparse.ArgumentParser(prog="filegate", description=
                                     "Check incoming files against a contract before loading them.")
    parser.add_argument("--version", action="version", version=f"filegate {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("check", help="check a file; exit code 1 means it was rejected")
    run.add_argument("contract", type=Path)
    run.add_argument("file", type=Path)
    run.add_argument("--control", type=_control, action="append", default=[], metavar="COLUMN=TOTAL",
                     help="expected total of a column, or rows=N; can be repeated")
    run.add_argument("--tolerance", type=_percent, default=Decimal(0), metavar="PERCENT",
                     help="allowed difference from control totals")
    run.add_argument("--history", type=Path, help="JSON file with previously accepted files")
    run.add_argument("--accept", action="store_true", help="add the file to the history if it passes")
    run.add_argument("--period", help="reporting period, when the file has no such column")
    run.add_argument("--strict", action="store_true", help="treat warnings as errors")
    run.add_argument("--format", choices=("text", "json", "github"), default="text")

    new = commands.add_parser("init", help="draft a contract from an existing file")
    new.add_argument("file", type=Path)
    new.add_argument("--encoding", default="utf-8-sig")
    new.add_argument("--delimiter", default=",")
    new.add_argument("--sheet")
    return parser


def _hidden(report):
    """Rules with more issues than are listed."""
    shown = {}
    for i in report.issues:
        shown[i.rule, i.column] = shown.get((i.rule, i.column), 0) + 1
    return [(rule, column, n - shown[rule, column])
            for (rule, column), n in report.counts.items() if n > shown[rule, column]]


def _escape(text, is_property=False):
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if is_property else text


def render(report, path, form, failed):
    if form == "json":
        return json.dumps({
            "file": str(path), "accepted": not failed, "period": report.period, "rows": report.rows,
            "totals": {k: str(v) for k, v in report.totals.items()},
            "issues": [vars(i) for i in report.issues],
            "counts": [{"rule": r, "column": c, "count": n} for (r, c), n in report.counts.items()],
        }, indent=2, ensure_ascii=False)
    out = []
    for i in report.issues:
        text = f"{i.column}: {i.message}" if i.column else i.message
        if form == "github":
            line = f",line={i.line}" if i.line else ""
            out.append(f"::{i.level} file={_escape(str(path), True)}{line},title={i.rule}::{_escape(text)}")
        else:
            out.append(f"  {i.level:7} {'line ' + str(i.line) if i.line else 'file':>10}  {i.rule}: {text}")
    if form == "text":
        out += [f"  ... and {n} more: {rule}{' in ' + column if column else ''}"
                for rule, column, n in _hidden(report)]
        out.insert(0, f"{'REJECTED' if failed else 'ACCEPTED'} {path.name}: {report.rows} rows"
                   + (f", period {report.period}" if report.period else ""))
    return "\n".join(out)


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Windows consoles may not be UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    try:
        if args.command == "init":
            print(infer.draft(args.file, args.encoding, args.delimiter, args.sheet), end="")
            return 0
        if args.accept and not args.history:
            parser.error("--accept needs --history")
        contract = load(args.contract)
        past = history.load(args.history) if args.history else []
        report = check(args.file, contract, dict(args.control), args.tolerance, past, args.period)
        failed = report.failed(args.strict)
        output = render(report, args.file, args.format, failed)
        if output:
            print(output)
        if args.accept and not failed:
            if report.period is None:
                raise ContractError("the period is unknown: set file.period in the contract or pass --period")
            history.accept(args.history, past, args.file.name, report)
        return 1 if failed else 0
    except ReadError as error:
        print(f"REJECTED {args.file.name}: {error}", file=sys.stderr)
        return 1
    except (ContractError, OSError, ValueError, LookupError) as error:
        print(f"filegate: {error}", file=sys.stderr)
        return 2
