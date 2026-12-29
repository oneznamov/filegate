"""Remembers accepted files, to spot copies and sudden changes in the next ones."""
from __future__ import annotations

import json
import os
from pathlib import Path


def load(path) -> list:
    path = Path(path)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1:
        raise ValueError(f"{path.name}: unsupported history version")
    return data["files"]


def accept(path, entries, file_name, report):
    """Adds the file, replacing an earlier version of the same period."""
    entry = {"period": report.period, "file": file_name, "rows": report.rows,
             "totals": {k: str(v) for k, v in report.totals.items()}, "fingerprint": report.fingerprint}
    files = sorted([e for e in entries if e["period"] != report.period] + [entry], key=lambda e: e["period"])
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps({"version": 1, "files": files}, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    os.replace(temporary, path)  # a crash cannot leave half a file
