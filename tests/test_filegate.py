import json
from decimal import Decimal

import pytest
from openpyxl import Workbook

from filegate.check import check
from filegate.cli import main
from filegate.contract import ContractError, load

CONTRACT = """
[file]
key = ["month", "shop"]
period = "month"
copy_min_rows = 2

[columns.month]
type = "date"

[columns.shop]
pattern = "S\\\\d"

[columns.units]
type = "integer"
min = 0

[columns.value]
type = "decimal"
required = false

[drift]
rows = 50
value = 30
"""
HEADER = "month,shop,units,value\n"
GOOD = HEADER + "2026-01-01,S1,2,10.50\n2026-01-01,S2,3,20\n"


@pytest.fixture
def run(tmp_path):
    def _run(content, contract=CONTRACT, **options):
        (tmp_path / "c.toml").write_text(contract, encoding="utf-8")
        (tmp_path / "f.csv").write_bytes(content if isinstance(content, bytes) else content.encode())
        return check(tmp_path / "f.csv", load(tmp_path / "c.toml"), **options)
    return _run


def rules(report):
    return [(i.rule, i.column, i.line) for i in report.issues]


def test_good_file(run):
    report = run(GOOD)
    assert not report.issues
    assert (report.rows, report.period) == (2, "2026-01-01")
    assert report.totals == {"units": 5, "value": Decimal("30.50")}


@pytest.mark.parametrize("row, expected", [
    ("2026-01-01,X1,1,1", ("pattern", "shop", 2)),
    ("2026-01-01,S1,-1,1", ("range", "units", 2)),
    ("2026-01-01,S1,1.5,1", ("type", "units", 2)),
    ("2026-01-01,S1,,1", ("empty", "units", 2)),
    ("2026-01-01,S1,1,nan", ("type", "value", 2)),
    ("2026-01-01,S1,1,1_000", ("type", "value", 2)),
    ("01.01.2026,S1,1,1", ("type", "month", 2)),
    ("2026-01-01,S1,1", ("width", None, 2)),
])
def test_bad_row(run, row, expected):
    assert rules(run(HEADER + row + "\n")) == [expected]


def test_optional_value_may_be_empty(run):
    assert not run(HEADER + "2026-01-01,S1,1,\n").issues


def test_header_problems_stop_the_check(run):
    report = run("month,shop,units,extra\nbad,bad,bad,bad\n")
    assert rules(report) == [("header", "value", 1), ("header", "extra", 1)]


def test_line_numbers_survive_multiline_cells(run):
    contract = '[columns.note]\n[columns.n]\ntype = "integer"\n'
    assert rules(run('note,n\n"two\nlines",1\nok,x\n', contract)) == [("type", "n", 4)]


def test_duplicate_and_mixed_period(run):
    report = run(GOOD + "2026-01-01,S1,1,1\n2026-02-01,S1,1,1\n")
    assert rules(report) == [("duplicate", None, 4), ("mixed_period", "month", None)]


def test_many_issues_are_counted_but_not_listed(run):
    report = run(HEADER + "".join(f"2026-01-01,S1,x{n},1\n" for n in range(50)))
    assert report.counts["type", "units"] == 50
    assert len([i for i in report.issues if i.rule == "type"]) == 5


def test_control_total_and_tolerance(run):
    assert rules(run(GOOD, controls={"value": Decimal("31")})) == [("control_total", "value", None)]
    assert not run(GOOD, controls={"value": Decimal("31")}, tolerance=Decimal(2)).issues
    assert rules(run(GOOD, controls={"rows": Decimal(3)})) == [("control_total", "rows", None)]


def test_european_numbers(run):
    contract = '[file]\ndelimiter = ";"\ndecimal = ","\nthousands = " "\n[columns.v]\ntype = "decimal"\n'
    assert run("v\n1 234,50\n", contract).totals["v"] == Decimal("1234.50")
    assert rules(run("v\n1.50\n", contract)) == [("type", "v", 2)]


def test_wrong_encoding_is_reported(tmp_path, capsys):
    (tmp_path / "c.toml").write_text("[columns.v]\n")
    (tmp_path / "f.csv").write_bytes("v\ncafé\n".encode("cp1252"))
    assert main(["check", str(tmp_path / "c.toml"), str(tmp_path / "f.csv")]) == 1
    assert "not utf-8-sig" in capsys.readouterr().err


def test_reference_file(run, tmp_path):
    (tmp_path / "shops.csv").write_text("code\nS1\n")
    contract = '[columns.shop]\nreference = "shops.csv:code"\n'
    assert rules(run("shop\nS1\nS9\n", contract)) == [("reference", "shop", 3)]
    with pytest.raises(ContractError, match="no column"):
        run("shop\nS1\n", contract.replace(":code", ":nope"))


@pytest.mark.parametrize("text, message", [
    ("[columns.a]\ntipe = 'text'\n", "unknown option tipe"),
    ("[columns.a]\ntype = 'money'\n", "type must be"),
    ("[file]\nkey = 'a'\n[columns.a]\n", "must be a list"),
    ("[file]\nkey = ['b']\n[columns.a]\n", "b is not described"),
    ("[columns.a]\nmin = 1\n", "only with numbers"),
    ("[columns.a]\n[drift]\na = 5\n", "not a numeric column"),
    ("[file]\n", "at least one"),
])
def test_contract_mistakes(tmp_path, text, message):
    (tmp_path / "c.toml").write_text(text)
    with pytest.raises(ContractError, match=message):
        load(tmp_path / "c.toml")


def test_history_finds_copies_and_drift(tmp_path, capsys):
    contract, history = tmp_path / "c.toml", tmp_path / "h.json"
    contract.write_text(CONTRACT)

    def month(number, rows):
        path = tmp_path / f"m{number}.csv"
        path.write_text(HEADER + "".join(f"2026-0{number}-01,{r}\n" for r in rows))
        code = main(["check", str(contract), str(path), "--history", str(history), "--accept"])
        return code, capsys.readouterr().out

    assert month(1, ["S1,1,100", "S2,1,100"])[0] == 0
    code, out = month(2, ["S2,1,100.0", "S1,1,100"])  # other order and number format, same data
    assert code == 1 and "copy: same data as 2026-01-01 (m1.csv)" in out
    code, out = month(3, ["S1,1,40", "S2,1,41"])
    assert code == 0 and "value changed by -60%" in out
    periods = [f["period"] for f in json.loads(history.read_text())["files"]]
    assert periods == ["2026-01-01", "2026-03-01"]  # the rejected copy is not remembered
    assert month(1, ["S1,1,100", "S2,1,100"])[0] == 0  # the same month again is a normal reload


def test_strict_and_formats(tmp_path, capsys):
    (tmp_path / "c.toml").write_text('[columns.v]\ntype = "integer"\n')
    (tmp_path / "f.csv").write_text("v\nx\n")
    args = ["check", str(tmp_path / "c.toml"), str(tmp_path / "f.csv"), "--format"]
    assert main([*args, "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["accepted"] is False and data["issues"][0]["line"] == 2
    main([*args, "github"])
    assert "line=2,title=type::v: 'x' is not a whole number" in capsys.readouterr().out


def test_excel(tmp_path):
    book = Workbook()
    book.active.append(["code", "v"])
    book.active.append([7, 0.1 + 0.2])
    book.active.append([None, None])
    book.save(tmp_path / "f.xlsx")
    (tmp_path / "c.toml").write_text('[columns.code]\n[columns.v]\ntype = "decimal"\n')
    report = check(tmp_path / "f.xlsx", load(tmp_path / "c.toml"))
    assert not report.issues
    assert (report.rows, report.totals["v"]) == (1, Decimal("0.3"))


def test_init_output_accepts_the_same_file(tmp_path, capsys):
    (tmp_path / "f.csv").write_text("day,code,qty,price,note\n2026-01-05,007,3,1.5,\n2026-01-06,008,4,2,ok\n")
    assert main(["init", str(tmp_path / "f.csv")]) == 0
    text = capsys.readouterr().out
    (tmp_path / "c.toml").write_text(text)
    contract = load(tmp_path / "c.toml")
    assert [c.type for c in contract.columns.values()] == ["date", "text", "integer", "decimal", "text"]
    assert contract.columns["note"].required is False
    assert main(["check", str(tmp_path / "c.toml"), str(tmp_path / "f.csv")]) == 0


def test_missing_file_is_a_usage_error(tmp_path):
    (tmp_path / "c.toml").write_text("[columns.v]\n")
    assert main(["check", str(tmp_path / "c.toml"), str(tmp_path / "none.csv")]) == 2
