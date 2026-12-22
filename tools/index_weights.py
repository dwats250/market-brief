"""Rebuild `config/index_weights.json`: the shares of ten companies behind one SPY unit, from the trust's own filing.

    python tools/index_weights.py --nport primary_doc.xml --filed 2026-11-25 --accession 0001410368-26-123764 \
        --nav 700.00 --report-document "..." --out config/index_weights.json

Offline: it reads one Form N-PORT-P document already downloaded from sec.gov (CIK 884394, public about 60 days after
each quarter ends). `--nav` is the trust's net asset value per unit on the same date: its semi-annual report (N-30D)
states it for March 31 and September 30; for the other two quarters use the fund's official close of that day. The file
holds share counts and weights, never a price. `--compare OLD.json` prints how the weights changed.
"""

import argparse
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"n": "http://www.sec.gov/edgar/nport"}
SPY_CIK = "0000884394"
# Alphabet's two share classes are one company here, both priced by GOOG.
COMPANIES = {"NVDA": ["US67066G1040"], "AAPL": ["US0378331005"], "MSFT": ["US5949181045"], "AMZN": ["US0231351067"],
             "GOOG": ["US02079K3059", "US02079K1079"], "META": ["US30303M1027"], "AVGO": ["US11135F1012"],
             "TSLA": ["US88160R1014"], "MU": ["US5951121038"], "AMD": ["US0079031078"]}
MAX_AGE_DAYS = 190  # carried two filings on, no company's weight was more than 0.14 points off (six checks, 2024-26)


def build(xml, nav, filed, accession, report=""):
    root = ET.fromstring(xml)
    text = lambda path, node=root: (node.findtext(path, "", NS) or "").strip()  # noqa: E731
    if text(".//n:genInfo/n:regCik") != SPY_CIK:
        raise ValueError("not a filing of SPY's trust")
    units = float(text(".//n:netAssets")) / nav
    held = {}
    for row in root.findall(".//n:invstOrSec", NS):
        isin = row.find(".//n:isin", NS)
        if isin is not None:
            held[isin.get("value")] = (float(text("n:balance", row)), float(text("n:pctVal", row)))
    companies = {}
    for symbol, isins in COMPANIES.items():
        missing = [isin for isin in isins if isin not in held]
        if missing:
            raise ValueError(f"{symbol}: {missing} not in the filing; check for a new share class or identifier")
        companies[symbol] = dict(per_1000_units=round(sum(held[i][0] for i in isins) / units * 1000, 4),
                                 weight_pct=round(sum(held[i][1] for i in isins), 3))
    return dict(schema="mb-index-weights/1", fund="SPY", as_of=text(".//n:repPdDate"), filed=filed,
                max_age_days=MAX_AGE_DAYS,
                note="Company shares behind 1,000 SPY units on `as_of`, and their weight that day. Used for ESTIMATES "
                     "only (`market_brief.beneath`). Rebuild with tools/index_weights.py when the next filing is out, "
                     "and at once after a share split of any company here.",
                source=dict(document="Form N-PORT-P, SPDR S&P 500 ETF Trust", accession=accession,
                            url=f"https://www.sec.gov/Archives/edgar/data/884394/{accession.replace('-', '')}/"
                                "primary_doc.xml",
                            sha256=hashlib.sha256(xml).hexdigest(), unit_value_from=report),
                companies=companies)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--nport", type=Path, required=True)
    parser.add_argument("--nav", type=float, required=True)
    parser.add_argument("--filed", required=True)
    parser.add_argument("--accession", required=True)
    parser.add_argument("--report-document", default="")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    table = build(args.nport.read_bytes(), args.nav, args.filed, args.accession, args.report_document)
    if args.compare:
        old = json.loads(args.compare.read_text())["companies"]
        for symbol, row in table["companies"].items():
            print(symbol, f"{old[symbol]['weight_pct']:.3f} -> {row['weight_pct']:.3f}")
    args.out.write_text(json.dumps(table, indent=2, ensure_ascii=False) + "\n")
    print(args.out, table["as_of"], f"{sum(r['weight_pct'] for r in table['companies'].values()):.2f}% of the trust")


if __name__ == "__main__":
    main()
