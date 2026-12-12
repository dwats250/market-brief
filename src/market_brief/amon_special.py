"""Render the owner-approved R1 special with the native publication chrome."""
import re
from hashlib import sha256
from pathlib import Path

from markupsafe import Markup

from .amon_sections import environment

R1_SHA256 = "c02df1b4fa9db008dfd74c3333ebf20b8f139452b69dd4726593dd5d9effca1d"
SPECIAL_ROUTE = "special/price-of-money"
SOURCE_LINKS = re.compile(r'(<a href="https://[^"]+">[^<]+</a>(?: · <a href="https://[^"]+">[^<]+</a>)*\.?)(?=</(?:p|figcaption|div)>)')


def render_special(original: Path) -> str:
    """Use only the pinned editorial input. Its original document stays in custody."""
    data = original.read_bytes()
    if sha256(data).hexdigest() != R1_SHA256:
        raise ValueError("SR-SPECIAL-01-R1 HTML does not match the approved source")
    env = environment()
    source_line = env.get_template("_amon_publication.html.j2").module.source_line
    body = re.search(r"<main\b[^>]*>(.*?)</main>", data.decode("utf-8"), re.S)[1]
    body = re.sub(r'<div class="print-(?:head|foot)[^"]*">.*?</div>', "", body)
    body = body.replace(
        '<div class="mast"><span class="name">Amon Hen / The Second Read</span>'
        '<span class="meta">Special edition · December 9, 2026</span></div>',
        '<p class="eyebrow">Special edition · <time datetime="2026-12-09">December 9, 2026</time></p>',
    )
    body = body.replace('class="dek"', 'class="deck"')
    body = body.replace(
        'class="pair" role="group" aria-label="Policy decisions"',
        'class="pair policy-pair" role="group" aria-label="Policy decisions"',
    )
    body = re.sub(r"(· )(2:00 p.m. ET|9:45 a.m. ET)(?=</span>)",
                  r'\1<span class="ah-num">\2</span>', body)
    body = body.replace('<strong class="v">4.00–4.25%</strong>',
                        '<strong class="v rate-range">4.00–4.25%</strong>')
    body = body.replace('<details><summary>', '<details class="ah-disclosure"><summary>')
    body = re.sub(
        r'( <a href="https://www.newyorkfed.org/markets/reference-rates/sofr">.*?</a>)'
        r'\. The \+1 bp spread is our calculation\.',
        r' The +1 bp spread is our calculation.\1.',
        body,
    )
    body = SOURCE_LINKS.sub(lambda m: source_line(Markup(m[1])), body)
    # The NY Fed license link is part of its required attribution sentence.
    return env.get_template("amon-special.html").render(
        site_root="../../..", current="second-read", article=Markup(body),
    )
