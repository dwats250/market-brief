"""Tests for AH-LIBRARY-02 integration onto the AH-BRIEF-06 visual foundation."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from market_brief import amon_library, amon_sections, render

ROOT = Path(__file__).resolve().parents[1]
HOLDS_PATH = ROOT / "experiments" / "amon-hen" / "release-holds.json"


class _AssetAndLinkParser(HTMLParser):
    """Collect element IDs, anchor hrefs, image srcs, and script tag counts."""

    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.hrefs: list[str] = []
        self.srcs: list[str] = []
        self.script_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        elem_id = attr_map.get("id")
        if elem_id:
            self.ids.add(elem_id)
        if tag == "a" and attr_map.get("href") is not None:
            self.hrefs.append(attr_map["href"] or "")
        elif tag == "img" and attr_map.get("src") is not None:
            self.srcs.append(attr_map["src"] or "")
        elif tag == "script":
            self.script_count += 1


def _load_release_holds() -> list[dict]:
    return json.loads(HOLDS_PATH.read_text(encoding="utf-8"))["holds"]


BRIEF_SOURCES_ANCHOR = "sources-coverage"


def test_the_brief_template_carries_the_anchor_the_shared_footer_links_to():
    assert f'id="{BRIEF_SOURCES_ANCHOR}"' in (ROOT / "templates" / "brief.html.j2").read_text(encoding="utf-8")


def _crawl_research_tree(
    output_dir: Path,
) -> tuple[list[Path], list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, str]]]:
    """Crawl all HTML files under `research/` for broken relative links, #anchors, and img srcs."""
    html_files = sorted((output_dir / "research").rglob("*.html"))
    parsed: dict[Path, _AssetAndLinkParser] = {}
    for html_file in html_files:
        parser = _AssetAndLinkParser()
        parser.feed(html_file.read_text(encoding="utf-8"))
        parsed[html_file] = parser

    root_index = (output_dir / "index.html").resolve()
    broken_links: list[tuple[str, str]] = []
    broken_anchors: list[tuple[str, str]] = []
    broken_imgs: list[tuple[str, str]] = []

    for html_file, parser in parsed.items():
        rel_file = html_file.relative_to(output_dir).as_posix()
        for href in parser.hrefs:
            if href.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            path_part, _, fragment = href.partition("#")
            target = (html_file.parent / path_part).resolve() if path_part else html_file.resolve()
            # `amon_sections.write_sections` writes secondary pages; root `index.html` comes from `amon_replay.build`.
            # The shared publication footer (AH-DESIGN-STANDARD-01) links every page to the Brief's own
            # `#sources-coverage`, which the Brief template always carries; the desk build's link check covers it.
            if target == root_index and fragment in ("", BRIEF_SOURCES_ANCHOR):
                continue
            if not target.exists():
                broken_links.append((rel_file, href))
                continue
            if fragment and target.suffix == ".html":
                target_parser = parsed.get(target)
                if target_parser is None:
                    target_parser = _AssetAndLinkParser()
                    target_parser.feed(target.read_text(encoding="utf-8"))
                    parsed[target] = target_parser
                if fragment not in target_parser.ids:
                    broken_anchors.append((rel_file, href))

        for src in parser.srcs:
            if src.startswith(("http://", "https://", "data:")):
                continue
            target = (html_file.parent / src).resolve()
            if not target.exists():
                broken_imgs.append((rel_file, src))

    return html_files, broken_links, broken_anchors, broken_imgs


@pytest.mark.private_tree
def test_review_library_renders_all_entries_figures_and_disclosures(tmp_path: Path):
    amon_sections.write_sections(tmp_path, holds=None)
    index_html = (tmp_path / "research" / "index.html").read_text(encoding="utf-8")

    assert 'id="reference-library"' in index_html
    assert 'id="research"' in index_html
    assert 'id="sheets"' in index_html
    for anchor, _ in render.LIBRARY_ROUTES.values():
        assert f'id="{anchor}"' in index_html

    # All 6 fx-wide and 6 fx-phone explanatory figures from amon-editorial.json are preserved.
    assert index_html.count('class="fx fx-wide"') == 6
    assert index_html.count('class="fx fx-phone"') == 6

    # All 11 entries (30 docs + 11 index.html entry landing pages + 1 research/index.html = 42 HTML files).
    rendered_docs = sorted((tmp_path / "research").rglob("*.html"))
    assert len(rendered_docs) == 42
    assert (tmp_path / "research" / "reference" / "yield-curve" / "reading.html").exists()
    assert (tmp_path / "research" / "reference" / "yield-curve" / "index.html").exists()
    assert (tmp_path / "research" / "research" / "fomc-december-2026" / "sheet.html").exists()
    assert (tmp_path / "research" / "research" / "fomc-december-2026" / "index.html").exists()

    # Zero <script tags, zero preview.css references, and progressive disclosure drawers on index and entry pages.
    assert '<details class="ah-disclosure">' in index_html
    for html_file in rendered_docs:
        content = html_file.read_text(encoding="utf-8")
        assert "<script" not in content.lower(), html_file
        assert "preview.css" not in content, html_file
        assert '<details class="ah-disclosure">' in content, html_file


@pytest.mark.private_tree
def test_release_library_excludes_held_entries_markers_and_cross_links(tmp_path: Path):
    holds = _load_release_holds()
    amon_sections.write_sections(tmp_path, holds=holds)
    research_dir = tmp_path / "research"
    index_html = (research_dir / "index.html").read_text(encoding="utf-8")

    # All 4 excluded slugs are absent from research/index.html and research/<domain>/<slug>/.
    for slug in amon_library.RELEASE_EXCLUDED_SLUGS:
        assert slug not in index_html
        assert not (research_dir / "research" / slug).exists()
        assert not (research_dir / "reference" / slug).exists()

    # All 7 non-held reference entries (7 * (2 docs + 1 index.html) + 1 research/index.html = 22 HTML files).
    collection = json.loads((amon_library.LIBRARY_DIR / "collection.json").read_text(encoding="utf-8"))
    expected_ref_slugs = {
        e["slug"] for e in collection["entries"] if e["slug"] not in amon_library.RELEASE_EXCLUDED_SLUGS
    }
    assert len(expected_ref_slugs) == 7
    for slug in expected_ref_slugs:
        assert (research_dir / "reference" / slug / "index.html").exists()
        assert (research_dir / "reference" / slug / "reading.html").exists()
        assert (research_dir / "reference" / slug / "sheet.html").exists()

    rendered_docs = sorted(research_dir.rglob("*.html"))
    assert len(rendered_docs) == 22

    # Zero release-holds.json markers appear in any HTML file under research/ (case-sensitive check).
    markers = [m for hold in holds for m in hold.get("markers", [])]
    assert markers
    excluded_entry_href_re = re.compile(
        r"(?:^|/)(?:reference|research)/(?:"
        + "|".join(re.escape(slug) for slug in sorted(amon_library.RELEASE_EXCLUDED_SLUGS))
        + r")(?:/|$)"
    )
    for html_file in rendered_docs:
        content = html_file.read_text(encoding="utf-8")
        assert "<script" not in content.lower(), html_file
        assert "preview.css" not in content, html_file
        for marker in markers:
            assert marker not in content, f"{marker!r} leaked in {html_file}"
        for href in re.findall(r'href="([^"]*)"', content):
            assert not excluded_entry_href_re.search(href), f"excluded href {href!r} in {html_file}"

    # Neutralized <span class="withheld-ref"> is present where cross-links were neutralized.
    neutralized_pages = [
        research_dir / "reference" / "overnight-money" / "reading.html",
        research_dir / "reference" / "reserves-and-treasury-cash" / "reading.html",
        research_dir / "reference" / "yield-curve" / "reading.html",
        research_dir / "reference" / "real-yields-and-breakevens" / "reading.html",
        research_dir / "reference" / "credit-spread-and-carry" / "reading.html",
        research_dir / "reference" / "equity-trading-sessions" / "reading.html",
    ]
    for page in neutralized_pages:
        assert '<span class="withheld-ref"' in page.read_text(encoding="utf-8"), page


@pytest.mark.private_tree
@pytest.mark.parametrize("use_holds", [False, True], ids=["review", "release"])
def test_all_internal_links_anchors_and_images_resolve(tmp_path: Path, use_holds: bool):
    holds = _load_release_holds() if use_holds else None
    amon_sections.write_sections(tmp_path, holds=holds)

    html_files, broken_links, broken_anchors, broken_imgs = _crawl_research_tree(tmp_path)
    assert len(html_files) == (22 if use_holds else 42)
    assert broken_links == []
    assert broken_anchors == []
    assert broken_imgs == []


@pytest.mark.private_tree
@pytest.mark.parametrize("use_holds", [False, True], ids=["review", "release"])
def test_review_and_release_trees_pass_release_scan(tmp_path: Path, use_holds: bool):
    import sys

    scanner_dir = str(Path(__file__).resolve().parents[1] / "experiments" / "amon-hen")
    if scanner_dir not in sys.path:
        sys.path.insert(0, scanner_dir)
    import release_scan

    holds = _load_release_holds() if use_holds else None
    amon_sections.write_sections(tmp_path, holds=holds)
    findings = release_scan.scan(tmp_path, release=use_holds)
    assert findings == []
