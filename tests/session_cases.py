"""Invented editions for the tests of the session record and of what is drawn from it: `case` makes the facts of one
(`session_facts`), `play` puts editions through `session_record`, one after another, as the publisher does."""
import json
from datetime import timedelta

from shared_base import clock_of

from market_brief import session_facts, session_record
from market_brief.own_prints import previous

DAY, NEXT = "2027-02-10", "2027-02-11"  # a Wednesday and the Thursday after it, in winter
OUT = "2027-02-12T00:00:00+00:00"


def words(read, run, spy):
    """A read from its headline alone, or from the fields given."""
    given = dict(headline=read) if isinstance(read, str) else dict(read)
    tests = [dict(id=f"watch-{run}-{number}", condition="c", confirm="f", changes="x", horizon="SESSION",
                  ends=None, phrase="Into the close") | test for number, test in enumerate(given.pop("tests", []), 1)]
    return dict(take="", cites=[] if spy is None else ["SPY"]) | given | dict(tests=tests)


def case(checkpoint, spy=None, run=None, day=DAY, read=None, error=None, prints=None, late=1, **fields):
    """The facts of one invented edition, known `late` minutes after its clock; without a `read` at an hour that makes
    one, our checks refused it (`no_read`). `prints` are further percentages by symbol, traded in that minute; `error`
    gives facts that could not be taken."""
    at = (clock_of(day, checkpoint) + timedelta(minutes=late)).isoformat()
    run = f"live-{checkpoint.lower()}-{day}-{run or 1}"
    head = session_facts.untaken(dict(session=day, checkpoint=checkpoint, run_id=run, observed=at), error)
    if error:
        return head
    held = {symbol: [value, at] for symbol, value in (dict(SPY=spy) | (prints or {})).items() if value is not None}
    head.pop("error")
    return dict(
        head, code="abc123", carries=None, prints=held, rates={"treasury-10y": dict(value=4.12, day=previous(day))},
        read=None if read is None else words(read, run, spy),
        no_read=None if read or checkpoint not in session_record.READS else "synthesis_rejected",
        official=[], subjects=[], subject_rules="ran", subject_why=None, standouts=[], results=[], results_note=None,
        verdicts=[]) | fields


def play(*cases, files=None):
    """`{session: its lines}` after these editions, in the order given; a line keeps what `append` adds."""
    return {day: session_record.read(data) for day, data in kept(*cases, files=files).items()}


def kept(*cases, files=None):
    """The same as bytes. Every step may only add to what is there."""
    files = dict(files or {})
    for edition in cases:
        before = json.dumps(edition, sort_keys=True)
        earlier = {day: session_record.read(data) for day, data in files.items()}
        for day, line in session_record.lines(edition, earlier):
            files[day] = session_record.append(files.get(day, b""), [line], OUT)
        assert json.dumps(edition, sort_keys=True) == before, "the facts were changed"
    return files


def official(key="bls-cpi/2027-02-10T13:30:00+00:00", **more):
    return dict(key=key, name="Consumer Price Index", source="bls-cpi", published=f"{DAY}T13:30:00+00:00",
                period="January 2027", rows=[dict(measure="monthly change", value=0.9, unit="percent change")]) | more


def subject(rights="private", spy=0.8, **more):
    row = dict(symbol="SPY", value=spy, unit="%", baseline="2027-02-09 close", source="alpaca-iex",
               at=f"{DAY}T15:01:00+00:00")
    return dict(key="beneath", said="The index rose, its average company fell.", limit="A fund.", rule="beneath.v2/P1",
                rights=rights, rows=[row, dict(row, symbol="RSP", value=-0.3)], held=True, bar="ordinary") | more


# Under each label of the page the level and the confirmation, as `outcomes.answer` gives them.
ANSWERS = {"Confirmation met": ("confirmation_met", dict(state="met")),
           "True when written, and at the close": ("confirmation_met", dict(state="met", already=True)),
           "“Changes it” met": ("contradiction_met", dict(state="not_met")),
           "Confirmation not met": ("not_decided", dict(state="not_met")),
           "Neither condition fully met": ("neither_met", dict(state="not_fully_met")),
           "Partly met": ("not_decided", dict(state="partly_met")),
           "True at the close": ("not_decided", dict(state="evidence_missing", why="path", stood="true")),
           "Not true at the close": ("not_decided", dict(state="evidence_missing", why="path", stood="not true")),
           "Not decided": ("not_decided", dict(state="payout", why="payout"))}


def result(test, label="Confirmation met", why=None, **more):
    level, confirm = ANSWERS[label]
    return dict(test=test, label=label, text="“GLD stays lower”. GLD −3.10%.", rows=[], state=dict(
        level=level, basis="closing_prints", confirmation=confirm | (dict(why=why) if why else {}),
        contradiction=dict(state="not_met"))) | more


def grown(draft):
    """The whole page of a `amon_day.draft`, put together as the publisher does it: free parts filled, each line at the
    end of its part or after the line it names, the seal, the links to other days."""
    page = draft["first"]
    for name, html in draft["now"].items():
        mark = f'<section data-now="{name}">'
        assert page.count(mark + "</section>") == 1, name
        page = page.replace(mark, mark + html)
    for ident, part, after, html in draft["inserts"]:
        assert html.startswith(f'<article data-line="{ident}"') and html.count("</article>") == 1
        at = page.index(f'<i data-end="{part}">')
        if after:
            found = page.index("</article>\n", page.index(f'<article data-line="{after}"')) + len("</article>\n")
            assert found <= at and page.rindex("<div data-part=", 0, found) == page.rindex("<div data-part=", 0, at)
            at = found
        page = page[:at] + html + "\n" + page[at:]
    if draft["seal"]:
        page = page.replace('<div data-part="added"', '<hr data-seal>\n<div data-part="added"')
    start = page.index(">", page.index("<nav data-near")) + 1
    return page[:start] + draft["near"] + page[start:]
