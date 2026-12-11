"""Render the private reading desk from its dated editorial records, offline."""

import json
from pathlib import Path
from shutil import copyfile

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from . import amon_figures as figures

TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
NAVIGATION = (("Brief", ""), ("The Second Read", "second-read/"), ("Research", "research/"), ("About", "about/"))


def environment() -> Environment:
    """The shared template environment for the reading desk's own pages."""
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(default=True))
    # explanatory figures (AH-BRIEF-04): drawn from the numbers the page states, wide and phone compositions
    env.filters["figure"] = lambda spec, ident: Markup(figures.both(spec, ident))
    return env


def held_pages(holds) -> dict:
    """The release copy for each page a hold covers (AH-BRIEF-06): route -> the fields it replaces."""
    return {route: copy for hold in holds or () for route, copy in hold.get("pages", {}).items()}


def write_sections(output_dir: Path, holds=None) -> None:
    """Write all secondary destinations and the pinned Treasury figure. With `holds` (a release build), a page a hold
    covers is written from its release copy: the held material is left out, its reason stated in reader terms."""
    template = environment().get_template("amon-section.html")
    editorial = json.loads((TEMPLATES / "amon-editorial.json").read_text(encoding="utf-8"))
    released = held_pages(holds)
    research_page = None
    for route, page in editorial["pages"].items():
        page = dict(page, **released[route]) if route in released else page
        if route == "research":
            research_page = page
            continue
        directory = Path(output_dir) / route
        directory.mkdir(exist_ok=True, parents=True)
        html = template.render(page=page, navigation=NAVIGATION, references=())
        (directory / "index.html").write_text(html, encoding="utf-8")
    copyfile(TEMPLATES / "amon-treasury.svg", Path(output_dir) / "second-read" / "treasury-comparison.svg")
    from . import amon_library
    amon_library.write_library(
        Path(output_dir),
        holds=holds,
        page=research_page,
        references=editorial["references"],
    )
