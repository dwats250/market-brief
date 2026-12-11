"""Hash the system and user message `construct_prompt` builds for every retained request, under the code at argv[1].

    python -I tools/eval/flag_off_identity.py <code root> <archives dir> <out.json>

NARROW SCOPE: it feeds `construct_prompt` the archive's saved analyst context and a stub packet and hashes
system + NUL + user, with every flag as committed. Identical output from a base revision and from this tree therefore
proves only that the prompt text built from a saved context is unchanged. It does not rebuild the context, and does not
see the request payload, the attempt records, the model record or a rejection's attempt. A change made anywhere else on
the request path can leave it unchanged (a review made one in the context builder and it still printed identical
hashes). For the wider claim use `wire_identity.py`."""
import contextlib
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, sys.argv[1] + "/src")
from market_brief.synthesize import construct_prompt  # noqa: E402  (the code root is chosen at run time)

RUN = re.compile(r"^(\d{4}-\d\d-\d\d)_market-brief-run-(PREMARKET|OPEN_30M)-\d+_\d+\.zip$")
out = {}
for p in sorted(Path(sys.argv[2]).iterdir()):
    m = RUN.match(p.name)
    if not m:
        continue
    with zipfile.ZipFile(p) as a:
        mem = {Path(n).name: a.read(n) for n in a.namelist() if len(Path(n).parts) == 3}
    if "analyst_context.json" not in mem:
        continue
    meta = json.loads(mem["metadata.json"])
    if not (meta.get("model") or {}).get("input_bytes"):
        continue
    ctx = json.loads(mem["analyst_context.json"])
    with contextlib.redirect_stdout(io.StringIO()):
        s, u = construct_prompt({"run": {"checkpoint": m.group(2)}}, context=ctx)
    out[p.name] = hashlib.sha256((s + "\0" + u).encode()).hexdigest()
json.dump(out, open(sys.argv[3], "w"), indent=1, sort_keys=True)
print(len(out))
