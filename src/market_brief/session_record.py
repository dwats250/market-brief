"""The session record: what one edition said, found or learned, as lines of a file that only grows (`session-record/1`).

    lines(edition, earlier) -> [(session, line)]     # what the facts of one edition add to the record
    append(old, new, out_at) -> bytes                # the file with those lines at its end, chained by hash

`edition` is one file of `session_facts`; `earlier` the lines so far, `{session: [line, ...]}`, of its own session and
the few before it. Nothing else is read: no clock, no file, no network. So the same facts give the same lines on any
day, and what an edition could not know it cannot write. No line is ever changed: what comes later is a line of its own
with `as` (later, outcome, replaced, added) and `about`, the id of the earlier one.

One session has one file, a fact a line: `id`, `kind`, `edition`, `run`, `known_at` (the edition's evidence time),
`page` (whether a page may print it), what the kind needs, and from `append` `out_at` and `before`, the hash of the line
above. A page may show an `id`, so it holds no run, no test and no capital letter; the fields may.

The kinds: `open` and `seal` (the session by the exchange calendar), `edition` (every one, with its prices), `read` or
`no_read`, `official`, `index`, `subject`, `standout`, `result`. A line holds percentages and official values, never a
price, and no word here judges, explains or counts.
"""

import hashlib
import json
import re

from .evidence import timestamp
from .schedule import CHECKPOINTS as ORDER

SCHEMA = "session-record/1"
RULES = {"index": "index.v1", "turned": "turned.v1", "results": "watch-outcomes.v1"}
# Both limits, in percentage points, were chosen looking back at the 35 sessions from Nov 3 to Dec 22 2026.
INDEX, EACH = 1.0, 0.25
LIMITS = {"index": f"{INDEX:.1f} point from the last line, or the other side of zero with {EACH} on each",
          "turned": f"the index row on the other side of zero with {EACH} on each"}
READS = ("PREMARKET", "OPEN_30M")  # the editions that make an analysis
CLOSE = "CLOSE_1M"
UNDECIDED = ("Not decided", "unresolved")
# Why an hour that makes an analysis has none, by the page's own `basis` (`session_facts`), in the words of the record.
# Only the first is a refusal of ours; of a basis we do not know, nothing is said.
NO_READ = {"synthesis_rejected": "refused by our own checks", "synthesis_unavailable": "the call failed",
           "price_sources_unavailable": "not requested: no prices",
           "no_accepted_analysis": "none accepted this session, and none requested",
           "synthesis_not_accepted": "not accepted"}


# --- the file ---------------------------------------------------------------------------------------------------------

def _dump(line):
    return json.dumps(line, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _rows_of(data):
    # Only at our own line ends: a sentence may hold a character that `str.splitlines` takes for one.
    return [row for row in data.split(b"\n") if row]


def _hash(row):
    return hashlib.sha256(row).hexdigest() if row else None


def append(old, new, out_at):
    """`old` with the lines `new` after it. `out_at` is when the publication that brought them was verified."""
    above = _rows_of(old)[-1:]
    above, data = above[0] if above else b"", old
    for line in new:
        above = _dump(dict(line, out_at=out_at, before=_hash(above)))
        data += above + b"\n"
    return data


def read(data):
    return [json.loads(row) for row in _rows_of(data)]


def broken(data):
    """The number of the first line that cannot be read or whose `before` is not the hash of the line above; None when
    the chain is whole. The last line is held by nothing: whoever keeps the file keeps its hash."""
    above = b""
    for number, row in enumerate(_rows_of(data), 1):
        try:
            if json.loads(row)["before"] != _hash(above):
                return number
        except (ValueError, KeyError, TypeError):
            return number
        above = row
    return None


# --- one edition ------------------------------------------------------------------------------------------------------

def slug(text):
    """`text` as a part of an id: small letters and digits, everything else a hyphen."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _spy(line):
    return next((row["value"] for row in line.get("rows") or [] if row.get("symbol") == "SPY"), None)


def _turned(one, other):
    return one * other < 0 and min(abs(one), abs(other)) >= EACH


def _same(was, now):
    """Whether two answers to a watch are one, however a page words them: the same level and, where that does not say
    what became of its confirmation, the same state of it for the same reason. Where neither side came true, the page
    tells of both, so the other one's state counts too."""
    return was is not None and was["level"] == now["level"] and (
        now["level"] in ("confirmation_met", "contradiction_met", "both_met")
        or was["confirmation"] == now["confirmation"] and (
            now["level"] != "neither_met" or was["contradiction"]["state"] == now["contradiction"]["state"]))


class _Edition:
    """The facts of one edition beside the lines so far, and the lines it adds (`out`)."""

    def __init__(self, facts, earlier):
        self.facts, self.earlier, self.out = facts, earlier, []
        self.session, self.name, self.at = facts["session"], facts["edition"], timestamp(facts["known_at"])
        self.mine = earlier.get(self.session, [])
        self.editions = [line for line in self.mine if line["kind"] == "edition"]
        self.again = [line for line in self.editions if line["edition"] == self.name]  # the checkpoint was run before
        self.prefix = slug(self.name) + (f"~{len(self.again) + 1}" if self.again else "")
        self.prints = facts.get("prints", {})

    def add(self, kind, *names, to=None, page=True, **fields):
        """One line for the file of session `to`. Fields without a value are left out."""
        to = to or self.session
        fields = {key: value for key, value in fields.items() if value is not None}
        there = self.earlier.get(to, [])
        if "as" not in fields and any(line["kind"] == "seal" for line in there):
            fields["as"] = "added"  # the day was closed already
        # (a word of a person is no edition, and may not even name one)
        if after := [line for line in there if line["kind"] != "note" and timestamp(line["known_at"]) > self.at]:
            fields["late_after"] = after[-1]["edition"]  # this edition came out after a later one
        self.out.append((to, dict(
            id="/".join([self.prefix, *map(slug, (kind, *names))]), kind=kind, edition=self.name,
            run=self.facts["run"], known_at=self.facts["known_at"], page=page, **fields)))

    def row(self, symbol):
        value, at = self.prints[symbol]
        return dict(symbol=symbol, value=value, unit="%", baseline=f"{self.facts['previous']} close",
                    source="alpaca-iex", at=at)

    def rows(self, symbols):
        return [self.row(symbol) for symbol in dict.fromkeys(symbols) if symbol in self.prints] or None

    def written(self, kind):
        """This session's lines of one kind, those of this edition included."""
        return [line for line in [*self.mine, *(line for day, line in self.out if day == self.session)]
                if line["kind"] == kind]

    # --- the session and its editions

    def seals_owed(self):
        """An earlier session that nobody closed: its closing edition never came, and this one says so."""
        for day in sorted(day for day, there in self.earlier.items() if day < self.session and there):
            there = self.earlier[day]
            if any(line["kind"] == "seal" for line in there):
                continue
            editions = [line for line in there if line["kind"] == "edition"]
            if not editions:
                continue  # no edition came at all: nothing was begun that could be closed
            head = next(line for line in there if line["kind"] == "open")  # (a word of a person may stand above it)
            last = max(editions, key=lambda line: timestamp(line["known_at"]))
            self.add("seal", day, to=day, last_edition=last["edition"], said="No closing edition.", by="rule",
                     missing=self.missing(day, head["expected"], editions),
                     rows=[row for row in last.get("rows") or [] if row["symbol"] == "SPY"] or None)

    def missing(self, day, expected, editions):
        came = {line["edition"] for line in editions}
        return [checkpoint for checkpoint in expected if f"{day}-{checkpoint}" not in came]

    def opened(self):
        if not any(line["kind"] == "open" for line in self.mine):
            self.add("open", page=False, schema=SCHEMA, by="calendar",
                     **{key: self.facts[key] for key in ("session", "previous", "opens", "closes", "expected")})

    def itself(self, **fields):
        self.add("edition", page=False, about=self.again[-1]["id"] if self.again else None,
                 **{"as": "replaced" if self.again else None}, **fields)

    # --- what it said

    def said(self):
        facts, before = self.facts, next((line for line in reversed(self.mine) if (
            line["kind"] == "read" and line["edition"] == self.name) or (
            line["kind"] == "no_read" and line["of"] == self.name)), None)
        link = {"about": before and before["id"], "as": "replaced" if before else None}
        if found := facts["read"]:
            self.add("read", said=found["headline"], take=found["take"], cites=found["cites"], tests=found["tests"],
                     by="analyst", rows=self.rows(["SPY", "QQQ", *found["cites"]]), **link)
        elif facts["checkpoint"] in READS and facts["carries"] not in [line["run"] for line in self.again]:
            basis = facts.get("no_read")
            self.add("no_read", of=self.name, said="No accepted reading.", basis=basis, by="rule",
                     why=NO_READ.get(basis, "no reason on file"), rows=self.rows(["SPY"]), **link)
        told = {line["edition"] for line in self.written("edition")} | {
            line["of"] for line in self.written("no_read")}
        for checkpoint in READS:  # an edition that never came cannot say so itself
            name = f"{self.session}-{checkpoint}"
            if ORDER.index(checkpoint) < ORDER.index(facts["checkpoint"]) and name not in told:
                self.add("no_read", checkpoint, of=name, said="No edition came at this hour, and no reading.",
                         by="rule")

    def official(self):
        known = {line["key"] for there in self.earlier.values() for line in there if line["kind"] == "official"}
        for found in self.facts["official"]:
            if found["key"] not in known and found["published"][:10] >= self.facts["previous"]:
                self.add("official", found["key"], key=found["key"], said=found["name"], by="issuer",
                         source=found["source"], published=found["published"], period=found["period"],
                         rows=[dict(row, at=found["published"]) for row in found["rows"]] or None)

    # --- what its rules found

    def index(self):
        """The index far from where the last line left it. A read states it, a refused read does not; while there is
        neither read nor mark, the session's first price is the start."""
        now, before = self.rows(["SPY"]), sorted(
            (line for line in self.mine if _spy(line) is not None and timestamp(line["known_at"]) < self.at),
            key=lambda line: timestamp(line["known_at"]))
        marks = [line for line in before if line["kind"] in ("read", "index")]
        first = [line for line in before if line["kind"] == "edition"]
        since = marks[-1] if marks else first[0] if first else None
        if not now or self.facts["read"] or since is None:
            return
        was, value = _spy(since), now[0]["value"]
        if abs(round(value - was, 2)) >= INDEX or _turned(value, was):
            self.add("index", page=False, rows=now, since=dict(id=since["id"], value=was), by="rule",
                     rule=RULES["index"], limit=LIMITS["index"])

    def subjects(self):
        chosen = [line for line in self.mine if line["kind"] == "subject" and line.get("as") != "later"]
        for found in self.facts["subjects"]:
            if found["key"] not in {line["key"] for line in chosen}:
                self.add("subject", found["key"], page=found["rights"] == "cleared" and found.get("drawn", True),
                         key=found["key"],
                         said=found["said"], limit=found["limit"], by="rule", rule=found["rule"],
                         rights=found["rights"], rows=found["rows"] or None, not_held=None if found["held"] else True)
        now, told = self.rows(["SPY"]), {line.get("about") for line in self.mine if line["kind"] == "subject"}
        for line in chosen:
            was = _spy(line)
            if (now and was is not None and line["id"] not in told and timestamp(line["known_at"]) < self.at
                    and _turned(was, now[0]["value"])):
                self.add("subject", line["key"], "turned", page=line["page"], about=line["id"], key=line["key"],
                         by="rule", rule=RULES["turned"], limit=LIMITS["turned"], rows=now, was=was, **{"as": "later"})

    def standouts(self):
        seen = {(line["key"], line["said"]) for line in self.mine if line["kind"] == "standout"}
        new = [found for found in self.facts["standouts"] if (found["key"], found["text"]) not in seen]
        for number, found in enumerate(new, 1):
            self.add("standout", str(number), page=False, key=found["key"], said=found["text"], detail=found["detail"],
                     by="rule")

    # --- what became of what was said

    def results(self):
        """A watch with a new answer, one line an author, in the file of the session that set it. An answer that a later
        edition has told already is not taken back by one that comes late. The closing edition also tells what no line
        of the page has told: an hour that could not decide a watch leaves no such line (`page`)."""
        setters = {test["id"]: (day, line) for day, there in {
            **self.earlier, self.session: self.written("read")}.items()
            for line in there if line["kind"] == "read" for test in line["tests"]}
        before = [(line, item) for day in sorted(self.earlier) for line in self.earlier[day]
                  if line["kind"] == "result" and line["by"] == "rule" for item in line["items"]]
        told = {item["test"]: item["state"] for _, item in before}
        shown = {item["test"] for line, item in before if line["page"]}
        later = {item["test"] for line, item in before if timestamp(line["known_at"]) > self.at}

        def new(found):
            test, of = found["test"], setters.get(found["test"], ("",))[0]
            return test not in later and (not _same(told.get(test), found["state"]) or (
                self.facts["checkpoint"] == CLOSE and of == self.session and test not in shown))
        ours = [{key: value for key, value in dict(
            test=found["test"], label=found["label"], said=found["text"], state=found["state"],
            rows=found["rows"] or None).items() if value is not None} for found in self.facts["results"] if new(found)]
        theirs = [dict(test=found["test"], label=found["verdict"], said=found["text"])
                  for found in self.facts["verdicts"]]
        for by, items, fields in (("rule", ours, dict(rule=RULES["results"], note=self.facts["results_note"])),
                                  ("analyst", theirs, {})):
            items = [item for item in items if item["test"] in setters]
            for day in sorted({setters[item["test"]][0] for item in items}):
                own = [item for item in items if setters[item["test"]][0] == day]
                decided = any(item["label"] not in UNDECIDED for item in own)
                at_its_close = self.facts["checkpoint"] == CLOSE and day == self.session
                self.add("result", day, by, to=day, by=by, items=own,
                         page=decided or at_its_close if by == "rule" else decided and day < self.session,
                         about=sorted({setters[item["test"]][1]["id"] for item in own}), **{"as": "outcome"}, **fields)

    def closed(self):
        """The closing edition ends its session, once, with its prices when it has any."""
        if self.facts["checkpoint"] != CLOSE or any(line["kind"] == "seal" for line in self.mine):
            return
        rows = None
        if "error" not in self.facts:
            named = [symbol for line in self.written("read") for symbol in line["cites"]]
            named += [row["symbol"] for line in self.written("subject") if line["page"] for row in line.get("rows", [])]
            rows = self.rows(["SPY", "QQQ", *named])
        self.add("seal", closing=self.name, last_edition=self.name, said="Closed.", by="rule", rows=rows,
                 missing=self.missing(self.session, self.facts["expected"], self.written("edition")))


def lines(edition, earlier):
    """`[(session, line)]` that the facts of one edition add to the lines so far. Facts that could not be taken
    (`error`) say that the edition was there, and end the session when it was the closing one; nothing else is known."""
    new = _Edition(edition, earlier)
    if edition["run"] in [line["run"] for line in new.again]:
        return []  # said already: a second try, a rebuild
    new.seals_owed()
    new.opened()
    if "error" in edition:
        new.itself(why=edition["error"])
        new.closed()
        return new.out
    new.itself(rows=[new.row(symbol) for symbol in new.prints], code=edition["code"], carries=edition["carries"],
               rates=[dict(id=ident, **rate) for ident, rate in edition["rates"].items()] or None,
               subject_rules=edition["subject_rules"])
    for step in (new.said, new.official, new.index, new.subjects, new.standouts, new.results, new.closed):
        step()
    return new.out
