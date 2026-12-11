"""The Second Read on the reading desk (AH-BRIEF-02): frozen issues as editable records, one native template.

An issue is never rebuilt with new data. `extract` turns an accepted original share edition (hash-pinned) into a
structured record (mast, banner, headline, deck, metrics, provenance line, thread, labelled sections, figures kept
as their original SVG markup) and `render_issue` draws it with the original essay stylesheet (`letter.css`, copied
byte for byte from the accepted edition). Records stay in the gitignored `local/` tree because an issue's rights
status travels with it (Issue 001 is limited circulation); only the code, template and stylesheet are committed.
"""

import hashlib
import re
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

from . import amon_figures as figures
from .amon_sections import environment

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
        "circle", "line", "path", "rect", "polyline", "polygon", "stop", "use", "ellipse"}


class _Children(HTMLParser):
    """Collect the direct children of the fragment as (tag, attrs, outer, inner) source slices."""

    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source, self.depth, self.found, self.start = source, 0, [], None
        self.lines = [0]
        for line in source.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))

    def _offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        if self.depth == 0:
            self.start = (tag, dict(attrs), self._offset(), self._offset() + len(self.get_starttag_text()))
        if tag not in VOID:
            self.depth += 1
        elif self.depth == 0:
            tag, attrs, begin, inner = self.start
            self.found.append((tag, attrs, self.source[begin:inner], ""))

    def handle_startendtag(self, tag, attrs):
        if self.depth == 0:
            begin = self._offset()
            self.found.append((tag, dict(attrs), self.source[begin:begin + len(self.get_starttag_text())], ""))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        self.depth -= 1
        if self.depth == 0:
            name, attrs, begin, inner = self.start
            end = self._offset()
            close = self.source.index(">", end) + 1
            self.found.append((name, attrs, self.source[begin:close], self.source[inner:end]))


def children(fragment):
    """The direct child elements of an HTML fragment, each as (tag, attrs, outer, inner)."""
    parser = _Children(fragment)
    parser.feed(fragment)
    parser.close()
    if parser.depth:
        raise ValueError("unbalanced fragment")
    return parser.found


def _classes(attrs):
    return (attrs.get("class") or "").split()


def _text(fragment):
    return unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def _metrics(attrs, inner):
    items = []
    for _tag, item_attrs, _outer, item_inner in children(inner):
        if "m" not in _classes(item_attrs):  # the arrow between paired values
            items.append({"arrow": item_inner})
            continue
        parts = {(_classes(a) or [""])[0]: (a, body) for _t, a, _o, body in children(item_inner)}
        key_attrs, key = parts["k"]
        value_attrs, value = parts["v"]
        items.append({"key": key, "value": value, "tone": [c for c in _classes(value_attrs) if c != "v"],
                      "flags": [c for c in _classes(item_attrs) if c != "m"]})
    return {"kind": "metrics", "variant": [c for c in _classes(attrs) if c != "metrics"], "items": items}


def _block(tag, attrs, outer, inner):
    classes = _classes(attrs)
    if tag == "p" and "lbl" in classes:
        match = re.match(r"\s*<strong>(.*?)</strong>\s*(.*)", inner, re.S)
        return {"kind": "label", "tone": [c for c in classes if c != "lbl"],
                "label": match.group(1), "body": match.group(2)}
    if tag == "div" and "metrics" in classes:
        return _metrics(attrs, inner)
    figure = attrs.get("id") if tag == "figure" else None
    if figure:  # one page, several figures: each figure's title/description ids become its own (R3 reused t/d)
        outer = re.sub(r'(id|aria-labelledby)="([a-z]{1,2}(?: [a-z]{1,2})?)"',
                       lambda m: f'{m.group(1)}="{" ".join(f"{figure}-{n}" for n in m.group(2).split())}"', outer)
    return {"kind": "markup", "html": outer}


def extract(source: str, *, edition: str, sha256: str, origin: str) -> dict:
    """One frozen share edition as a structured record. Refuses bytes that are not the pinned original."""
    actual = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if actual != sha256:
        raise ValueError(f"{edition}: source sha256 {actual} is not the pinned {sha256}")
    main = re.search(r"<main>(.*)</main>", source, re.S).group(1)
    record = {"edition": edition, "source_sha256": sha256, "origin": origin,
              "title": _text(re.search(r"<title>(.*?)</title>", source, re.S).group(1)),
              "lang": re.search(r'<html lang="([^"]+)"', source).group(1),
              "stamp": None, "sections": [], "evidence": None, "closing": []}
    for tag, attrs, outer, inner in children(main):
        classes = _classes(attrs)
        if "mast" in classes:
            (_t, _a, _o, series), (_t2, _a2, _o2, issue) = children(inner)
            record["mast"] = {"series": series, "issue": issue}
        elif "banner" in classes:
            record["banner"] = {"tone": [c for c in classes if c != "banner"], "html": inner}
        elif tag == "h1":
            record["headline"] = inner
        elif "stamp" in classes:
            record["stamp"] = inner
        elif "dek" in classes:
            record["deck"] = inner
        elif "metrics" in classes:
            record["metrics"] = _metrics(attrs, inner)
        elif "mnote" in classes:
            record["provenance"] = inner
        elif "thread" in classes:
            steps = [re.match(r"<b>(.*?)</b>(.*)", li, re.S) for _t, _a, _o, li in children(inner)]
            record["thread"] = [{"title": step.group(1), "text": step.group(2)} for step in steps]
        elif tag == "section" and "evid" in classes:
            record["evidence"] = inner
        elif tag == "section":
            parts = children(inner)
            heading = parts[0]
            if heading[0] != "h2":
                raise ValueError(f"{edition}: a section without its heading")
            record["sections"].append({"heading": heading[3], "blocks": [_block(*part) for part in parts[1:]]})
        else:
            record["closing"].append(outer)
    missing = [k for k in ("mast", "banner", "headline", "deck", "metrics", "provenance", "thread") if k not in record]
    if missing:
        raise ValueError(f"{edition}: the opening lacks {missing}")
    return record


def add_phone_compositions(record: dict, phone_figures: dict) -> None:
    """Beside each listed figure's original drawing, its phone composition (AH-BRIEF-04, amon_figures): the page
    shows the original from 700px up and the composition below. The original markup is otherwise untouched."""
    done = set()
    for section in record["sections"]:
        for block in section["blocks"]:
            for figure, kind in phone_figures.items():
                if block["kind"] == "markup" and f'<figure class="fig e" id="{figure}">' in block["html"]:
                    html = block["html"].replace("<svg ", '<svg class="fx fx-wide fx-original" ', 1)
                    phone = figures.phone_composition(kind, html, f"{figure}-phone")
                    block["html"] = html.replace("</svg>", "</svg>" + phone, 1)
                    done.add(figure)
    missing = set(phone_figures) - done
    if missing:
        raise ValueError(f"{record['edition']}: no figure {sorted(missing)} to compose for phones")


def letter_css() -> str:
    """The accepted essay stylesheet, unchanged."""
    return (Path(__file__).resolve().parents[2] / "templates" / "letter.css").read_text(encoding="utf-8")


def render_issue(record: dict, *, site_root: str = "..", navigation=()) -> str:
    """One issue page: the original essay stylesheet, the record's own words and figures."""
    template = environment().get_template("letter-issue.html")
    return template.render(issue=record, css=letter_css(), site_root=site_root, navigation=navigation)


def write_letters(output_dir: Path, letters_dir: Path, catalog: list, navigation=(), withheld=None) -> list:
    """Extract and render each catalogued issue that is present locally; return what was written. Nothing is written
    beside the originals: the record is derived from the pinned bytes on every build. An issue in `withheld` (route ->
    reader notice, a release build) is listed with its notice and no page; its original is untouched."""
    written = []
    withheld = withheld or {}
    for entry in catalog:
        source = Path(letters_dir) / entry["file"]
        if not source.exists():
            continue
        record = extract(source.read_text(encoding="utf-8"), edition=entry["edition"], sha256=entry["sha256"],
                         origin=entry["origin"])
        if entry["route"] in withheld:
            written.append(dict(entry, headline=_text(record["headline"]), deck="", banner=withheld[entry["route"]],
                                withheld=True))
            continue
        add_phone_compositions(record, entry.get("phone_figures") or {})
        directory = Path(output_dir) / "second-read" / entry["route"]
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "index.html").write_text(render_issue(record, site_root="../..", navigation=navigation),
                                              encoding="utf-8")
        written.append(dict(entry, headline=_text(record["headline"]), deck=_text(record["deck"]),
                            banner=_text(record["banner"]["html"])))
    return written
