# filegate

[![tests](https://github.com/oneznamov/filegate/actions/workflows/ci.yml/badge.svg)](https://github.com/oneznamov/filegate/actions/workflows/ci.yml)

Checks incoming CSV and Excel files against a contract **before** they reach your database.

Partners send files by hand. Columns move, a month gets sent twice, a decimal comma turns 12,50 into 1250. The load succeeds and the error surfaces weeks later in a report. filegate stops such a file at the door and says what to fix, with line numbers you can forward to the sender.

```console
$ filegate check sales.toml sales_2026-01.csv --history accepted.json --accept
REJECTED sales_2026-01.csv: 321 rows, period 2026-01-01
  error         file  copy: same data as 2025-09-01 (sales_2025-09.csv)
```

This is a real case: the [published dataset](https://zenodo.org/records/18342253) in `examples/` contains September 2025 a second time, labelled January 2026.

## Install

```bash
pip install "filegate[excel] @ git+https://github.com/oneznamov/filegate"
```

Python 3.9 or later, on Linux, Windows and macOS. Reading CSV on Python 3.11+ needs no other packages.

## Quick start

Draft a contract from a file you trust, then edit it:

```bash
filegate init good_file.csv > sales.toml
filegate check sales.toml new_file.csv
```

```toml
[file]
key = ["outlet_code", "sku_code"]   # no duplicates
period = "period"                   # one period per file
min_rows = 100

[columns.period]
type = "date"

[columns.sku_code]
reference = "ref_sku.csv:sku_code"  # must exist in this list

[columns.units]
type = "integer"
min = 1

[columns.value]
type = "decimal"
min = 0

[drift]                             # warn about sudden changes, in percent
rows = 20
value = 40
```

## What it checks

| Rule | Finds |
|---|---|
| `header`, `width` | missing, extra or repeated columns, broken rows |
| `type`, `empty`, `range`, `pattern`, `values` | wrong values in a cell |
| `reference` | codes that are not in a reference file |
| `duplicate` | the same key twice |
| `mixed_period` | several periods in one file |
| `min_rows`, `control_total` | incomplete files: `--control value=1163000.43 --control rows=321` |
| `copy` | an old file sent again under a new period, even with rows in another order |
| `drift` (warning) | totals far from the median of the last three periods |

`copy` and `drift` need `--history`: a small JSON file with row counts, totals and hashes of accepted files. It contains no rows.

## Contract options

`[file]`: `encoding`, `delimiter`, `decimal`, `thousands`, `sheet`, `key`, `period`, `min_rows`, `allow_extra_columns`, `copy_min_rows`.

`[columns.<name>]`: `type` (`text`, `integer`, `decimal`, `date`), `required`, `min`, `max`, `values`, `pattern`, `format`, `reference`.

For European files set `delimiter = ";"` and `decimal = ","`. A value such as `1.50` is then rejected instead of being read as 150.

## In a pipeline

The exit code is 0 for an accepted file, 1 for a rejected one and 2 when the contract or the command is wrong.

```bash
filegate check sales.toml "$FILE" --history accepted.json --accept && ./load.sh "$FILE"
```

`--format json` is for scripts. `--format github` marks the lines in a pull request. `--strict` turns warnings into errors.

## Limits

- Keys are kept in memory. A file with 500,000 rows took 5 seconds and 180 MB on a laptop.
- Formulas in Excel are read as their last saved values.
- Rules that compare columns with each other are not supported yet.

## License

MIT. The sample data in `examples/` is derived from [this dataset](https://zenodo.org/records/18342253), CC BY 4.0: prices within a month are summed and the data is split into monthly files.
