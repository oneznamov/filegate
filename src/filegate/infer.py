"""Drafts a contract from an existing file."""
from __future__ import annotations

import json
import re
from datetime import datetime

from .readers import read

DATE_FORMATS = ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m/%d/%Y", "%Y%m%d")


def _is_date(value, fmt):
    try:
        return bool(datetime.strptime(value, fmt))
    except ValueError:
        return False


def _type(values):
    if not values:
        return ["type = \"text\""]
    for fmt in DATE_FORMATS:
        if all(_is_date(v, fmt) for v in values):
            return ['type = "date"', f"format = {json.dumps(fmt)}"]
    # Codes such as 00123 must stay text, or the leading zeros are lost.
    if not any(re.match(r"[+-]?0\d", v) for v in values):
        if all(re.fullmatch(r"[+-]?\d+", v) for v in values):
            return ['type = "integer"'] + (["min = 0"] if all(not v.startswith("-") for v in values) else [])
        if all(re.fullmatch(r"[+-]?\d+(\.\d+)?", v) for v in values):
            return ['type = "decimal"'] + (["min = 0"] if all(not v.startswith("-") for v in values) else [])
    return ['type = "text"']


def draft(path, encoding="utf-8-sig", delimiter=",", sheet=None) -> str:
    lines = read(path, encoding, delimiter, sheet)
    header = [h.strip() for h in next(lines, (1, []))[1]]
    rows = [r for _, r in lines if len(r) == len(header)]
    out = ["# Drafted from one file. Review the types and limits before using it.", "", "[file]"]
    if delimiter != ",":
        out.append(f"delimiter = {json.dumps(delimiter)}")
    if encoding != "utf-8-sig":
        out.append(f"encoding = {json.dumps(encoding)}")
    if sheet:
        out.append(f"sheet = {json.dumps(sheet, ensure_ascii=False)}")
    out += ["min_rows = 1", '# key = ["..."]     # columns that identify a row',
            '# period = "..."    # column with the reporting period']
    for i, name in enumerate(header):
        values = [r[i].strip() for r in rows]
        filled = [v for v in values if v]
        out += ["", f"[columns.{json.dumps(name, ensure_ascii=False)}]", *_type(filled)]
        if len(filled) < len(values):
            out.append("required = false")
    return "\n".join(out) + "\n"
