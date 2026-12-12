"""Hash what a synthesis attempt would put on the wire and record, under the code at argv[1], with no network.

    python -I tools/eval/wire_identity.py <code root> <archives dir> <out.json>

For every retained production run archive that holds a narrative (accepted or rejected), the OpenRouter synthesis route
(`synthesize_openrouter`) is driven with the archive's own saved analyst context and evidence packet and a STAND-IN
requester that returns that narrative. Per archive the output holds hashes of: the full request payload as it would be
sent (system and user message, response format, provider settings), every `on_request` attempt record, the
returned model record (or the rejection's attempt record) and the outcome, and of the analyst context rebuilt from the
archive's evidence. Run it once with an extracted base revision and once with
this tree; `cmp` of the two output files proves that, with every flag as committed, the wire payload, the attempt
records, the model record and the rejection attempts are byte-identical to the base.

It cannot reach the network: the API key is removed from the environment, `socket` connections and `urllib` requests
raise, and the only requester is the stand-in (asserted to have been the one called, and never the default).
What it does NOT compare: the rendered page, the stored run archive, the day sheet, or any route other than
OpenRouter. The narrower `flag_off_identity.py` hashes only the system and user message of `construct_prompt` over
the saved context and a stub packet, so it cannot see a change made anywhere else on the request path (a flag read in
the context builder, an attempt record, the payload settings)."""
import contextlib
import hashlib
import io
import json
import os
import re
import socket
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, sys.argv[1] + "/src")
os.environ.pop("OPENROUTER_API_KEY", None)


def _no_network(*_args, **_kwargs):
    raise AssertionError("wire_identity must never reach the network")


socket.socket.connect = _no_network
socket.create_connection = _no_network
urllib.request.urlopen = _no_network
from market_brief import synthesize as S  # noqa: E402  (the code root is chosen at run time)
from market_brief.context import analyst_context, edition_profile  # noqa: E402

RUN = re.compile(r"^(\d{4}-\d\d-\d\d)_market-brief-run-(PREMARKET|OPEN_30M)-\d+_\d+\.zip$")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def main(code_root, archives, target):
    out = {}
    for path in sorted(Path(archives).iterdir()):
        if not RUN.match(path.name):
            continue
        with zipfile.ZipFile(path) as archive:
            members = {Path(n).name: archive.read(n) for n in archive.namelist() if len(Path(n).parts) == 3}
        if "analyst_context.json" not in members or "evidence.json" not in members:
            continue
        narrative = members.get("narrative.json") or members.get("narrative.rejected.json")
        if narrative is None:
            continue
        context, packet = json.loads(members["analyst_context.json"]), json.loads(members["evidence.json"])
        sent, seen, calls = [], [], []

        def stand_in(payload, key):
            calls.append(key)
            sent.append(payload)
            return {"id": "r1", "model": "anthropic/claude-opus-5.5", "provider": "Anthropic",
                    "choices": [{"finish_reason": "stop", "message": {"content": narrative.decode()}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10, "cost": 0.01}}

        record = {}
        # The saved context is what the request is built from, so a change to how the context is BUILT would be
        # invisible above. Rebuild it from the same evidence under this code and hash it as well (no continuity or
        # comparisons: those are not retained with the archive).
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                rebuilt = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
            record["context_rebuilt"] = digest(rebuilt)
        except Exception as exc:  # noqa: BLE001  (an error is itself a result to compare)
            record["context_rebuilt"] = type(exc).__name__ + ":" + str(exc)[:120]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                accepted, model = S.synthesize_openrouter(packet, api_key="stand-in", requester=stand_in,
                                                          context=context,
                                                          on_request=lambda attempt: seen.append(dict(attempt)))
            model.pop("requested_at")
            record.update(outcome="accepted", model=digest(model), keys=list(model), narrative=digest(accepted))
        except ValueError as exc:
            attempt = dict(getattr(exc, "attempt", {}) or {})
            attempt.pop("requested_at", None)
            record.update(outcome=type(exc).__name__ + ":" + str(exc)[:200], attempt=digest(attempt),
                          keys=list(attempt))
        assert calls and all(key == "stand-in" for key in calls), "only the stand-in requester may be used"
        for attempt in seen:
            attempt.pop("requested_at", None)
        record.update(on_request=digest(seen), payload=digest(sent), payload_keys=[list(p) for p in sent])
        out[path.name] = record
    Path(target).write_text(json.dumps(out, indent=1, sort_keys=True))
    print(len(out), "archives,", sum(r["outcome"] == "accepted" for r in out.values()), "accepted")


if __name__ == "__main__":
    main(*sys.argv[1:4])
