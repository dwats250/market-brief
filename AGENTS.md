# Market Brief

This repository is public. Keep credentials, private paths, licensed raw payloads and private research out of it.

- Read `PROJECT_STATE.md` and the current task's plan. Keep changes inside Market Brief and the requested slice.
- Deterministic admitted sources and calculations own facts. Analysts consume prepared artifacts and never fetch.
- Validate fail-closed before accepting output or advancing continuity. Carry structured prior state, never old
  brief prose, as evidence.
- `main` is the production writer: scheduled runs commit `publish/` to it. Workflows, the scheduler and experiment
  switches in `config/` change only with the owner's instruction. Candidate work stays on a branch.
- A published page, an accepted analysis, a retained run and a delivery are four separate outcomes.
- Cuttingboard is optional read-only upstream context; do not import or modify it.
- Preserve the visual identity and plain reader language. Keep SAMPLE and experiment state out of production.
- Check changed behaviour with `.venv/bin/python3 -m pytest -q` and `ruff check src tests`, and look at any
  rendered page you changed. A worktree without `.venv` can use another worktree's with `PYTHONPATH=src`.
