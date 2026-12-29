"""Reads and validates the TOML contract that describes a file."""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field, fields
from decimal import Decimal
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

TYPES = ("text", "integer", "decimal", "date")
NUMERIC = ("integer", "decimal")


class ContractError(ValueError):
    """The contract itself is wrong, as opposed to the file being checked."""


@dataclass
class Column:
    name: str
    type: str = "text"
    required: bool = True
    min: Decimal | None = None
    max: Decimal | None = None
    values: list | None = None
    pattern: str | None = None
    format: str = "%Y-%m-%d"
    reference: str | None = None


@dataclass
class Contract:
    folder: Path
    columns: dict[str, Column]
    encoding: str = "utf-8-sig"
    delimiter: str = ","
    decimal: str = "."
    thousands: str = ""
    sheet: str | None = None
    key: list = field(default_factory=list)
    period: str | None = None
    min_rows: int = 1
    allow_extra_columns: bool = False
    copy_min_rows: int = 20
    drift: dict[str, Decimal] = field(default_factory=dict)


def _known(options, cls, where, skip=()):
    unknown = set(options) - {f.name for f in fields(cls)} | (set(options) & set(skip))
    if unknown:
        raise ContractError(f"{where}: unknown option {', '.join(sorted(unknown))}")


def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{where} must be a number")
    return Decimal(str(value))


def load(path) -> Contract:
    path = Path(path)
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ContractError(f"{path.name}: {error}") from None
    extra = set(raw) - {"file", "columns", "drift"}
    if extra:
        raise ContractError(f"unknown section {', '.join(sorted(extra))}")
    if not raw.get("columns"):
        raise ContractError("the contract needs at least one [columns.<name>] section")

    columns = {}
    for name, options in raw["columns"].items():
        where = f"columns.{name}"
        _known(options, Column, where, skip=("name",))
        column = Column(name, **options)
        if column.type not in TYPES:
            raise ContractError(f"{where}: type must be one of {', '.join(TYPES)}")
        for bound in ("min", "max"):
            if getattr(column, bound) is not None:
                if column.type not in NUMERIC:
                    raise ContractError(f"{where}: {bound} works only with numbers")
                setattr(column, bound, _number(getattr(column, bound), f"{where}.{bound}"))
        if column.pattern is not None:
            try:
                re.compile(column.pattern)
            except re.error as error:
                raise ContractError(f"{where}: bad pattern: {error}") from None
        columns[name] = column

    options = raw.get("file", {})
    _known(options, Contract, "file", skip=("folder", "columns", "drift"))
    contract = Contract(path.resolve().parent, columns, **options)
    if not isinstance(contract.key, list):
        raise ContractError("file: key must be a list of columns")
    if contract.decimal == contract.thousands:
        raise ContractError("file: decimal and thousands separators must differ")
    for name in [*contract.key, *([contract.period] if contract.period else [])]:
        if name not in columns:
            raise ContractError(f"file: column {name} is not described")
    for name, percent in raw.get("drift", {}).items():
        if name != "rows" and (name not in columns or columns[name].type not in NUMERIC):
            raise ContractError(f"drift: {name} is not a numeric column")
        contract.drift[name] = _number(percent, f"drift.{name}")
    return contract
