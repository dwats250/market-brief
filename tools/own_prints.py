"""Rebuild the private record of the Brief's own prints by clock (`market_brief.own_prints`) from kept run folders.

    python tools/own_prints.py --runs FOLDER --out FILE

Offline. Every `evidence.json` under FOLDER is read and none is changed; FILE must lie outside every repository.
"""

import argparse
import json
from pathlib import Path

from market_brief import own_prints


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    record, refused = own_prints.build(json.loads(path.read_text()) for path in
                                       sorted(args.runs.rglob("evidence.json")))
    own_prints.save(args.out, record)
    held = record["editions"]
    print(f"{len(held)} editions, {held[0]['session']} to {held[-1]['session']}," if held else "no edition,",
          sum(len(e["prints"]) for e in held), "prints;", len(refused), "packets refused")
    for run, why in refused:
        print(" ", run, why)


if __name__ == "__main__":
    main()
