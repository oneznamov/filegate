"""Yields (line number, list of cell texts) from CSV and Excel files."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path


class ReadError(ValueError):
    """The file cannot be read at all."""


def read(path, encoding="utf-8-sig", delimiter=",", sheet=None, decimal="."):
    if Path(path).suffix.lower() in (".xlsx", ".xlsm"):
        yield from _excel(path, sheet, decimal)
    else:
        yield from _csv(path, encoding, delimiter)


def _csv(path, encoding, delimiter):
    try:
        with open(path, newline="", encoding=encoding) as f:
            reader, line = csv.reader(f, delimiter=delimiter, strict=True), 1
            for row in reader:
                if row:
                    yield line, row
                line = reader.line_num + 1  # a quoted cell may span several lines
    except UnicodeDecodeError as error:
        raise ReadError(f"not {encoding}: {error.reason} at byte {error.start}") from None
    except csv.Error as error:
        raise ReadError(f"line {line}: {error}") from None


def _text(value, decimal):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float):
        # Excel stores 0.1 + 0.2 as 0.30000000000000004 but shows 15 digits.
        return format(value, ".15g").replace(".", decimal) if not value.is_integer() else str(int(value))
    return str(value)


def _excel(path, sheet, decimal):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ReadError("Excel support is not installed: pip install 'filegate[excel]'") from None
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except Exception as error:  # openpyxl raises many unrelated types for broken files
        raise ReadError(f"not a readable Excel file: {error}") from None
    try:
        if sheet is not None and sheet not in book.sheetnames:
            raise ReadError(f"no sheet {sheet!r}, found: {', '.join(book.sheetnames)}")
        page = book[sheet] if sheet is not None else book.worksheets[0]
        width = None
        for line, row in enumerate(page.iter_rows(values_only=True), 1):
            cells = [_text(v, decimal) for v in row]
            if any(cells):
                if width is None:  # formatting often leaves empty columns on the right
                    width = max(i for i, c in enumerate(cells, 1) if c)
                while len(cells) > width and not cells[-1]:
                    cells.pop()
                yield line, cells + [""] * (width - len(cells))
    finally:
        book.close()
