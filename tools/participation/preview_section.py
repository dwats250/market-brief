"""Render the participation partial alone, in the Brief's own tokens and CSS, for a visual check (offline).

    python tools/participation/preview_section.py DIGEST.json OUT.html [--checkpoint-at ISO] [--session YYYY-MM-DD]
                                                  [--carried]

With --carried the page shows the dated reference a later (11:00 ET) edition carries instead of the section.
The page is the partial inside a minimal frame that carries the foundation, Brief and participation CSS; it is not the
production page. The lead's integration renders the real page.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from jinja2 import Environment, FileSystemLoader, select_autoescape  # noqa: E402

from market_brief import participation  # noqa: E402

FRAME = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Participation preview</title><style>{{ css|safe }}</style></head><body><main>
{% include "_amon_participation.html.j2" %}
</main></body></html>"""


def render(digest, run, carried=False):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    palette = "\n".join((ROOT / "templates" / "brief.html.j2").read_text(encoding="utf-8").splitlines()[5:9])
    css = palette + "\n" + "\n".join((ROOT / "templates" / name).read_text(encoding="utf-8") for name in (
        "amon-foundation.css", "_amon_brief.css", "_amon_publication.css", "_amon_brief_participation.css"))
    if carried:
        session = run["session"]["date"]
        later = {"run": {"checkpoint": "HOURLY_1100", "target_time": f"{session}T16:00:30+00:00",
                         "session": {"date": session}}}
        origin = {"checkpoint": run["checkpoint"], "target_time": run["target_time"], "run_id": "preview"}
        view = participation.carried_reference(digest, later, origin)
    else:
        view = participation.section(digest, {"run": run})
    return env.from_string(FRAME).render(css=css, participation_view=view, site_root=".", library={}), view


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("digest")
    ap.add_argument("out")
    ap.add_argument("--checkpoint-at", default=None)
    ap.add_argument("--session", default=None)
    ap.add_argument("--carried", action="store_true")
    args = ap.parse_args(argv)
    digest = json.loads(Path(args.digest).read_text(encoding="utf-8"))
    session = args.session or digest["session_date"]
    run = {"checkpoint": "OPEN_30M", "target_time": args.checkpoint_at or f"{session}T15:01:30+00:00",
           "session": {"date": session}}
    html, _ = render(digest, run, args.carried)
    Path(args.out).write_text(html, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
