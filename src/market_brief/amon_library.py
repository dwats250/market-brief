"""Render the AH-LIBRARY-02 collection onto the AH-BRIEF-06 visual foundation."""

import json
import re
from pathlib import Path
from shutil import copy2

from markupsafe import Markup

from . import amon_sections as sections

LIBRARY_DIR = Path(__file__).resolve().parents[2] / "library"
RELEASE_EXCLUDED_SLUGS = frozenset({
    "fomc-december-2026",
    "autumn-2026-market-structure",
    "reading-a-market-claim",
    "mi-235-overnight-open",
})


def _audience_label(audience: str) -> str:
    return "Owner only" if audience.startswith("Owner only") else "Private"


_HELD_LINK_RE = re.compile(
    r'<a href="(?:\.\./)+(?:reference|research)/'
    r'(?:fomc-december-2026|autumn-2026-market-structure|reading-a-market-claim|mi-235-overnight-open)'
    r'/[^"]*">(.*?)</a>',
    re.DOTALL,
)
_PRIVATE_MAILBOX_LI_RE = re.compile(
    r'<li>(?:(?!</li>).)*(?:hermes-to-asher|asher-to-hermes|hermes-asher-mailbox|chatgpt-to-hermes)(?:(?!</li>).)*</li>',
    re.DOTALL,
)
_PRIVATE_MAILBOX_LINK_RE = re.compile(
    r'<a href="[^"]*(?:hermes-asher-mailbox|asher-to-hermes|hermes-to-asher|chatgpt-to-hermes)[^"]*">(.*?)</a>',
    re.DOTALL,
)
_PRIVATE_MAILBOX_TOKEN_RE = re.compile(
    r'https?://github\.com/dwats250/hermes-asher-mailbox[^\s<"\']*|'
    r'\b(?:hermes-asher-mailbox|asher-to-hermes|hermes-to-asher|chatgpt-to-hermes)\b',
)
_LOCAL_PATH_RE = re.compile(r'/home/[a-z][^\s<"\')]+')
_SUBSECOND_UTC_RE = re.compile(r'(\d{4}-\d\d-\d\d)T(\d\d:\d\d):\d\d\.\d+(?:[+-]\d\d:\d\d|Z)?')
_WITHHELD_SOURCE_LI_RE = re.compile(
    r'<li>(?:(?!</li>).)*MI-235(?:(?!</li>).)*</li>',
    re.DOTALL,
)


def _neutralize_held_link(match: re.Match[str]) -> str:
    label = match.group(1)
    if "MI-235" in label:
        label = "withheld study record" if "record" in label.lower() else "withheld overnight study"
    return f'<span class="withheld-ref" title="Held back from this release edition">{label}</span>'


def _rewrite_fragment(html: str, holds_active: bool = False) -> str:
    """Rewrite fragment asset paths for `research/<domain>/<slug>/<doc>.html` depth,
    sanitize internal paths/mailbox/sub-second stamps on all served pages, and neutralize
    cross-links to held entries when `holds_active`."""
    html = html.replace('src="../../assets/', 'src="../../../assets/')
    html = re.sub(r'href="(?:\.\./)+assets/', 'href="../../../assets/', html)
    if holds_active:
        html = _HELD_LINK_RE.sub(_neutralize_held_link, html)
        html = _WITHHELD_SOURCE_LI_RE.sub(
            '<li><span class="withheld-ref" title="Held back from this release edition">'
            "Internal research record, not published</span></li>",
            html,
        )
    html = _PRIVATE_MAILBOX_LI_RE.sub(
        '<li><span class="withheld-ref" title="Internal mailbox record, not published">'
        "Internal research record, not published</span></li>",
        html,
    )
    html = _PRIVATE_MAILBOX_LINK_RE.sub(r'\1', html)
    html = _PRIVATE_MAILBOX_TOKEN_RE.sub('internal research archive', html)
    html = _LOCAL_PATH_RE.sub('[local research path]', html)
    html = _SUBSECOND_UTC_RE.sub(r'\1 \2 UTC', html)
    return html


def _primary_slug(documents: list[dict]) -> str:
    for d in documents:
        if d.get("preview", "").endswith("/index.html"):
            return d["slug"]
    slugs = [d["slug"] for d in documents]
    if "record" in slugs:
        return "record"
    if "reading" in slugs:
        return "reading"
    return slugs[0]


def write_library(
    output_dir: Path,
    holds=None,
    library_dir: Path = LIBRARY_DIR,
    page=None,
    references=(),
) -> None:
    """Render `research/index.html`, entry pages, and referenced assets into `output_dir`."""
    col = json.loads((library_dir / "collection.json").read_text(encoding="utf-8"))
    all_sorted = sorted(
        col["entries"],
        key=lambda e: (0 if e["domain"] == "reference" else 1, e.get("order", 999)),
    )
    holds_active = bool(holds)
    if holds_active:
        entries = [e for e in all_sorted if e["slug"] not in RELEASE_EXCLUDED_SLUGS]
    else:
        entries = all_sorted
    excluded_count = len(all_sorted) - len(entries)

    for e in entries:
        e["audience_label"] = _audience_label(e.get("audience", "Private."))
        e["sheet_doc"] = next((d for d in e["documents"] if d["slug"] == "sheet"), None)
        e["primary_slug"] = _primary_slug(e["documents"])
        e["provenance_assets"] = list(
            dict.fromkeys(
                asset_rel
                for d in e["documents"]
                for asset_rel in d.get("assets", [])
                if not asset_rel.startswith("owner-only:")
            )
        )

    env = sections.environment()
    index_tpl = env.get_template("amon-library-index.html")
    entry_tpl = env.get_template("amon-library-entry.html")

    research_dir = Path(output_dir) / "research"
    research_dir.mkdir(parents=True, exist_ok=True)

    ref_entries = [e for e in entries if e["domain"] == "reference"]
    res_entries = [e for e in entries if e["domain"] == "research"]
    (research_dir / "index.html").write_text(
        index_tpl.render(
            page=page,
            reference_entries=ref_entries,
            research_entries=res_entries,
            all_entries=entries,
            holds_active=holds_active,
            excluded_count=excluded_count,
            references=references,
        ),
        encoding="utf-8",
    )

    copied_assets: set[str] = set()
    for entry in entries:
        entry_dir = research_dir / entry["domain"] / entry["slug"]
        entry_dir.mkdir(parents=True, exist_ok=True)
        for doc in entry["documents"]:
            frag_path = library_dir / doc["fragment"]
            frag_html = _rewrite_fragment(
                frag_path.read_text(encoding="utf-8"),
                holds_active=holds_active,
            )
            rendered = entry_tpl.render(
                entry=entry,
                doc=doc,
                fragment_html=Markup(frag_html),
            )
            (entry_dir / f"{doc['slug']}.html").write_text(rendered, encoding="utf-8")
            if doc["slug"] == entry["primary_slug"]:
                (entry_dir / "index.html").write_text(rendered, encoding="utf-8")
            for asset_rel in doc.get("assets", []):
                if asset_rel.startswith("owner-only:") or asset_rel in copied_assets:
                    continue
                src_asset = library_dir / asset_rel
                if src_asset.exists():
                    dst_asset = Path(output_dir) / asset_rel
                    dst_asset.parent.mkdir(parents=True, exist_ok=True)
                    copy2(src_asset, dst_asset)
                    copied_assets.add(asset_rel)
