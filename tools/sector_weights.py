"""Rebuild `config/sector_weights.json`: the eleven sectors' weights in SPY, from the trust's own filing.

    python tools/sector_weights.py --nport primary_doc.xml --labels isin_sectors.json --filed 2026-11-25 \
        --accession 0001410368-26-123764 --out config/sector_weights.json

Offline: it reads one Form N-PORT-P document already downloaded from sec.gov (tools/index_weights.py reads the same
filing). `--labels` is `{ISIN: sector fund}`, kept outside the repository; the filing itself names no sector. A share
without a label stops the build, because a sector would then be short without anyone knowing. The file holds weights,
never a price.
"""

import argparse
import hashlib
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"n": "http://www.sec.gov/edgar/nport"}
SPY_CIK = "0000884394"
MAX_AGE_DAYS = 190  # as in tools/index_weights.py: until the filing after next is public


def build(xml, labels, filed, accession):
    root = ET.fromstring(xml)
    text = lambda path, node=root: (node.findtext(path, "", NS) or "").strip()  # noqa: E731
    if text(".//n:genInfo/n:regCik") != SPY_CIK:
        raise ValueError("not a filing of SPY's trust")
    held, missing = {}, []
    for row in root.findall(".//n:invstOrSec", NS):
        if text("n:assetCat", row) != "EC":
            continue
        isin = row.find(".//n:isin", NS)
        fund = labels.get(isin.get("value")) if isin is not None else None
        if fund is None:
            missing.append(text("n:name", row))
        else:
            held.setdefault(fund, []).append(float(text("n:pctVal", row)))
    if missing:
        raise ValueError(f"no sector for {', '.join(missing)}")
    return dict(schema="mb-sector-weights/1", fund="SPY", as_of=text(".//n:repPdDate"), filed=filed,
                max_age_days=MAX_AGE_DAYS, companies=sum(map(len, held.values())),
                note="Percent of the trust in each sector on `as_of`, under the name of that sector's fund. For "
                     "ESTIMATES only (`market_brief.halves`). The weights are the filing's; the sector of each share "
                     "is not in it: a public list of October 2026, completed by hand for thirteen shares. Rebuild with "
                     "tools/sector_weights.py when the next filing is out.",
                source=dict(document="Form N-PORT-P, SPDR S&P 500 ETF Trust", accession=accession,
                            url=f"https://www.sec.gov/Archives/edgar/data/884394/{accession.replace('-', '')}/"
                                "primary_doc.xml",
                            sha256=hashlib.sha256(xml).hexdigest()),
                sectors={fund: round(math.fsum(weights), 3) for fund, weights in sorted(held.items())})


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--nport", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--filed", required=True)
    parser.add_argument("--accession", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    table = build(args.nport.read_bytes(), json.loads(args.labels.read_text()), args.filed, args.accession)
    args.out.write_text(json.dumps(table, indent=2, ensure_ascii=False) + "\n")
    print(args.out, table["as_of"], table["companies"], "shares,", f"{sum(table['sectors'].values()):.2f}%")


if __name__ == "__main__":
    main()
