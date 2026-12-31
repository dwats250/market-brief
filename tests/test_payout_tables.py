"""`tools/payout_tables.py`: how long each table of payout dates still holds, said to an operator."""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

from market_brief import beneath, ex_dates, payouts

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("payout_tables", ROOT / "tools/payout_tables.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture
def held(monkeypatch, tmp_path):
    """The committed tables with the sector funds, SPY and GDX held through one chosen day in all three."""
    def use(through):
        table = json.loads(ex_dates.CONFIG.read_text())
        table["covered"] = [dict(symbols=["GDX", "SPY", *sorted(ex_dates.SECTOR_FUNDS)],
                                 **{"from": "2026-08-20", "through": through},
                                 sources=["ssga-schedule-2026"], admitted_at="2026-12-22T00:00:00+00:00"),
                            dict(symbols=["NVDA"], **{"from": "2026-08-20", "through": "2026-12-31"},
                                 sources=["nvidia-q3-fy2027"], admitted_at="2026-12-22T00:00:00+00:00")]
        amounts = json.loads(payouts.CONFIG.read_text())
        amounts["calendar"]["through"] = through
        under = json.loads(beneath.CONFIG.read_text())
        for symbol in ("SPY", "GDX"):
            under["payouts"][symbol]["covered"][1] = through
        for module, content in ((ex_dates, table), (payouts, amounts), (beneath, under)):
            path = tmp_path / module.CONFIG.name
            path.write_text(json.dumps(content))
            monkeypatch.setattr(module, "CONFIG", path)
    return use


def test_it_warns_from_thirty_days_before_and_not_sooner(held):
    held("2027-12-31")
    assert tool.report(date(2027, 11, 30), 30)[0] == 0
    code, lines = tool.report(date(2027, 12, 1), 30)
    assert code == 1
    assert any(line.startswith("config/ex_dates.json / GDX, SPY, the eleven sector funds / "
                               "ENDS SOON: 2027-12-31 (30 days)")
               for line in lines)
    code, lines = tool.report(date(2028, 1, 3), 30)
    assert code == 1 and any(line.startswith("config/payouts.json") and " / ENDED: 2027-12-31 (-3 days)" in line
                             for line in lines)


def test_a_company_or_an_invesco_fund_without_a_yearly_schedule_is_named_and_does_not_warn(held):
    held("2027-12-31")
    code, lines = tool.report(date(2027, 1, 4), 30)
    assert code == 0
    for start in ("config/ex_dates.json / NVDA / ended, and no", "config/beneath.json / RSP / ended, and no"):
        assert any(line.startswith(start) for line in lines), lines


def test_a_table_that_cannot_be_read_is_worse_than_one_that_ended_and_hides_no_other(held, monkeypatch, tmp_path):
    held("2026-12-31")
    monkeypatch.setattr(payouts, "CONFIG", tmp_path / "absent.json")
    code, lines = tool.report(date(2027, 1, 4), 30)
    assert code == 2 and any("config/payouts.json / NOT READ" in line for line in lines)
    assert any("config/ex_dates.json" in line and "ENDED" in line for line in lines)


def test_the_labs_table_is_read_in_both_its_forms(held, tmp_path):
    held("2027-12-31")
    path = tmp_path / "lab.json"
    path.write_text(json.dumps(dict(covers={"from": "2026-12-14", "through": "2026-12-31"},
                                    records=[dict(symbols=["SPY"])])))
    assert tool.report(date(2027, 1, 4), 30, path)[1][-1].startswith("Lab ex_dates.json / SPY / ENDED: 2026-12-31")
    path.write_text(json.dumps(dict(covered=[dict(symbols=["TLT"], through="2028-06-30",
                                                  sources=["ishares-2026-2028"])])))
    code, lines = tool.report(date(2027, 1, 4), 30, path)
    assert code == 0 and lines[-1].startswith("Lab ex_dates.json / TLT / holds: 2028-06-30")


def test_the_committed_tables_are_read(capsys):
    """Any day may come: only that every table is read is checked, never that it still holds."""
    assert tool.main([]) in (0, 1)
    said = capsys.readouterr().out
    assert "NOT READ" not in said and all(name in said for name in ("ex_dates.json", "payouts.json", "beneath.json"))
