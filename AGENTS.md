# Market Brief

This repository is public. Keep credentials, private paths, licensed raw payloads and private research out of it.

- Read "Now" in `PROJECT_STATE.md` (the rest of it is a record) and the current task's plan. Keep changes inside Market Brief and the requested slice.
- Deterministic admitted sources and calculations own facts. Analysts consume prepared artifacts and never fetch.
- Validate fail-closed before accepting output or advancing continuity. Carry structured prior state, never old
  brief prose, as evidence.
- `main` is the production writer: scheduled runs commit `publish/` to it. Workflows, the scheduler and experiment
  switches in `config/` change only with the owner's instruction. Candidate work stays on a branch.
- A change to the evidence, the analyst's context or the analysis record can stop Amon Hen, which reads every run
  archive with its own copy of this code. It goes there first. Amon Hen's `tools/brief_compat.py <this checkout> <commit>
  --gate` shows whether it can be read; green tests here do not (`tests/test_reader_contract.py` sees the record only).
- New behaviour ships behind a switch that is off; with it off, pages and paid requests stay byte for byte the same.
- A published page, an accepted analysis, a retained run and a delivery are four separate outcomes.
- Cuttingboard is optional read-only upstream context; do not import or modify it.
- Preserve the visual identity and plain reader language. Keep SAMPLE and experiment state out of production.
- Check changed behaviour with `.venv/bin/python3 -m pytest -q` and `ruff check src tests`, and look at any
  rendered page you changed. A worktree without `.venv` can use another worktree's with `PYTHONPATH=src`.
