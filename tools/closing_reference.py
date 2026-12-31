"""Keep the closes of the filing's day for `market_brief.halves`, from one kept run whose closes still reach that day.

    python tools/closing_reference.py --run EVIDENCE.json --out FILE

Offline. A run holds 65 closes. Use the newest one that still reaches the filing's day (`as_of` in
`config/sector_weights.json`): the reference then serves for the next 65 sessions. FILE holds prices, so it must lie
outside every repository.
"""

import argparse
import json
from pathlib import Path

from market_brief import halves, own_prints


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    kept = halves.reference(json.loads(args.run.read_text())["history"])
    own_prints.save(args.out, kept)
    print(f"closes of {kept['session']}, joined at {kept['joint']['session']}")


if __name__ == "__main__":
    main()
