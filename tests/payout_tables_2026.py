"""The three payout tables as they stood while 2026 was the last year held, for tests about its end. Entering a later
year (`tools/payout_schedule.py`) must not break a test about this one."""

import json
import re

from market_brief import beneath, ex_dates, payouts

LATER = re.compile(r".*-schedule-20(?:2[7-9]|[3-9]\d)")
END = "2026-12-31"


# One source, period or record, on one line or on several.
ENTRY = re.compile(r'[ \t]*(?:"[^"\n]+": )?\{[^{}]*\},?\n')


def _layout_kept(text):
    """`config/ex_dates.json` without what a later year added: whole entries only, so its layout stays its own."""
    later = [f'"{name}"' for name in json.loads(text)["sources"] if LATER.fullmatch(name)]
    kept = ENTRY.sub(lambda entry: "" if any(name in entry[0] for name in later) else entry[0], text)
    return re.sub(r",(\n\s*[\]}])", r"\1", kept)


def freeze(monkeypatch, folder):
    (folder / "ex_dates.json").write_text(_layout_kept(ex_dates.CONFIG.read_text()))
    table = json.loads(beneath.CONFIG.read_text())
    table["sources"] = {re.sub(r"\d{4}$", END[:4], name) if LATER.fullmatch(name) else name: row
                        for name, row in table["sources"].items()}
    for symbol, fund in table["payouts"].items():
        if LATER.fullmatch(str(fund.get("source"))):
            fund["source"] = re.sub(r"\d{4}$", END[:4], fund["source"])
            fund["covered"][1] = "2027-03-18" if symbol == "SPY" else END  # its prospectus gives the next date
            fund["dates"] = {day: status for day, status in fund["dates"].items() if day <= END}
    (folder / "beneath.json").write_text(json.dumps(table, indent=2, ensure_ascii=False) + "\n")
    text = payouts.CONFIG.read_text()
    through = json.loads(text)["calendar"]["through"]
    (folder / "payouts.json").write_text(text.replace(f'"through": "{through}"', f'"through": "{END}"'))
    for module, name in ((ex_dates, "ex_dates"), (beneath, "beneath"), (payouts, "payouts")):
        monkeypatch.setattr(module, "CONFIG", folder / f"{name}.json")
