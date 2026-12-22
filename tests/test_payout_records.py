"""The preparer of payout records (`tools/payout_records.py`): every number comes from the issuer's files."""
import importlib.util
import json
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from market_brief import ex_dates, payouts

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("payout_records", ROOT / "tools/payout_records.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

PAID = ["FUND NAME", "TICKER", "EX-DATE", "DIVIDEND ($)", "SHORT TERM CAPITAL GAIN ($)", "LONG TERM CAPITAL GAIN ($)"]
DATA = ["As of**", "Ticker", "NAV"]
DAY = "2027-03-22"


def book(path, *lines):
    """A workbook as the issuer writes it: shared strings, one sheet."""
    texts = [text for line in lines for text in line]
    cells = iter(range(len(texts)))
    sheet = "".join("<row>" + "".join(f'<c r="{chr(65 + n)}{at}" t="s"><v>{next(cells)}</v></c>'
                                      for n, _ in enumerate(line)) + "</row>" for at, line in enumerate(lines, 1))
    space = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w") as out:
        out.writestr("xl/sharedStrings.xml", f"<sst {space}>" + "".join(
            f"<si><t>{escape(text)}</t></si>" for text in texts) + "</sst>")
        out.writestr("xl/worksheets/sheet1.xml", f"<worksheet {space}><sheetData>{sheet}</sheetData></worksheet>")
    return path


@pytest.fixture
def desk(tmp_path, monkeypatch):
    table = json.loads(payouts.CONFIG.read_text())
    table["calendar"]["through"] = "2027-06-18"
    table["funds"] = ["XLP", "XLU"]
    table["records"] = [row for row in table["records"] if row["symbol"] in table["funds"]]
    (tmp_path / "payouts.json").write_text(tool.written(table))
    (tmp_path / "ex_dates.json").write_text(json.dumps(dict(
        schema=ex_dates.SCHEMA, sources=dict(i=dict(kind="issuer_schedule")), records=[dict(
            symbols=["XLP", "XLU", "GDX"], ex_date=DAY, status="scheduled", source="i",
            admitted_at="2027-01-04T00:00:00+00:00")])))
    monkeypatch.setattr(payouts, "CONFIG", tmp_path / "payouts.json")
    monkeypatch.setattr(ex_dates, "CONFIG", tmp_path / "ex_dates.json")

    class Later(tool.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2027, 3, 23, 20, tzinfo=tz)
    monkeypatch.setattr(tool, "datetime", Later)
    amounts = [PAID, ["Staples", "XLP", "03/22/2027", "0.500000", "0.010000", "0.002000"],
               ["Utilities", "XLU", "03/22/2027", "0.310000", "", ""],
               ["Utilities", "XLU", "12/21/2026", "0.350029", "", ""], ["Other", "BIL", "03/22/2027", "9.0", "", ""]]
    data = [["Past performance"], DATA, ["Mar 19 2027", "XLP", "$1,090.50"], ["Mar 19 2027", "XLU", "$43.49"]]

    def run(*flags, amounts=amounts, data=data, stamp="20270322T120500Z"):
        return tool.main(["--ex-date", DAY, str(book(tmp_path / f"d_{stamp}.xlsx", *amounts)),
                          str(book(tmp_path / f"p_{stamp}.xlsx", *data)), *flags])
    return run


def test_a_table_is_written_from_the_files_alone_and_is_valid(desk, capsys):
    before = json.loads(payouts.CONFIG.read_text())
    assert desk() == 0 and json.loads(payouts.CONFIG.read_text()) == before  # a look writes nothing
    assert desk("--write") == 0
    table = payouts.load()
    assert table["records"][:len(before["records"])] == before["records"]
    staples, utilities = table["records"][-2:]
    assert (staples["amount"], staples["nav"]["dollars"]) == ("0.512000", "1091")  # every part, whole dollars
    assert (utilities["amount"], utilities["nav"]["dollars"], utilities["nav"]["date"]) == ("0.310000", "43",
                                                                                           "2027-03-19")
    assert utilities["known_at"] == "2027-03-22T12:05:00+00:00"
    assert "before: 0.350029 on 2026-12-21" in capsys.readouterr().out
    size = len(table["records"])
    assert desk("--write") == 0 and len(payouts.load()["records"]) == size  # run twice: added once


def test_a_missing_fund_is_named_and_the_others_can_still_be_written(desk, capsys):
    lines = [PAID, ["Utilities", "XLU", "03/22/2027", "0.310000", "", ""]]
    assert desk("--write", amounts=lines) == 1
    assert "XLP   MISSING" in capsys.readouterr().out
    assert payouts.load()["records"][-1]["symbol"] == "XLU"


def test_nothing_paid_is_written_only_from_a_file_of_a_later_day(desk):
    lines = [PAID, ["Utilities", "XLU", "03/22/2027", "0.310000", "", ""]]
    assert desk("--nothing-paid", "--write", amounts=lines) == 2
    assert desk("--nothing-paid", "--write", amounts=lines, stamp="20270323T120500Z") == 0
    assert [(r["symbol"], r["amount"]) for r in payouts.load()["records"][-2:]] == [("XLP", "0.000000"),
                                                                                  ("XLU", "0.310000")]


@pytest.mark.parametrize("change", [
    dict(amounts=[["FUND NAME", "TICKER", "EX-DATE", "AMOUNT"], ["U", "XLU", "03/22/2027", "0.31"]]),
    dict(data=[["As of**", "Ticker", "PRICE"], ["Mar 19 2027", "XLU", "$43.49"]]),
    dict(amounts=[PAID, *[["U", "XLU", "03/22/2027", "0.310000", "", ""]] * 2]),
    dict(amounts=[PAID, ["U", "XLU", "03/22/2027", "n/a", "", ""]]),
    dict(stamp="20270401T120500Z"), dict(stamp="morning")])
def test_what_it_cannot_read_it_refuses(desk, change, capsys):
    before = payouts.CONFIG.read_text()
    assert desk("--write", **change) == 2
    assert "REFUSED" in capsys.readouterr().err and payouts.CONFIG.read_text() == before


def test_a_value_of_the_ex_date_itself_is_not_used(desk, capsys):
    data = [DATA, ["Mar 22 2027", "XLP", "$90.00"], ["Mar 22 2027", "XLU", "$43.49"]]
    assert desk("--write", data=data) == 1
    assert "no net asset value from the two weeks before" in capsys.readouterr().out


def test_an_unusual_amount_and_a_correction_are_pointed_out(desk, capsys):
    desk("--write")
    lines = [PAID, ["U", "XLU", "03/22/2027", "0.900000", "", ""], ["U", "XLU", "12/21/2026", "0.350029", "", ""]]
    desk("--write", amounts=lines, stamp="20270322T180000Z")
    seen = capsys.readouterr()
    assert not seen.err, seen
    told = seen.out
    assert "over twice the one before" in told and "corrects 0.310000" in told
    held = [r["amount"] for r in payouts.load()["records"] if (r["symbol"], r["ex_date"]) == ("XLU", DAY)]
    assert held == ["0.310000", "0.900000"]  # the first stays: a run before the correction used it
