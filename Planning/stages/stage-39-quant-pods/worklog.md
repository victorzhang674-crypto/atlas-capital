# Stage 39 — Systematic & Stat-Arb pods · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-13 — Chat 1: gate, reading, plan (part 1)
- Owner's words: "please plan, execute and audit stage 39."
- Did: read `Project.md`, `PROGRESS.md`, the brief, spec §5–§9, the roadmap row, the Stage 22 (`quant/alpha`) and Stage 23 (`quant/statarb`) code including the pairs backtest, the Stage 38 pod framework (`base`, `mandate`, `registry`, `fundamental_ls`), the config classes and the test worlds (`tests/unit/quant/alpha/alpha_world.py`, `tests/unit/quant/statarb/statarb_world.py`, `tests/unit/agents/pods/pod_world.py`).
- Ran: `uv sync --group dev` (new worktree, no venv yet) → exit 0. Gate: `uv run pytest -q` at `22bea36` → 8533 passed, 92 deselected, exit 0 in 12 min 04 s (`artifacts/gate-pytest.txt`).
- Wrote `plan.md` (readings R1–R11, decisions D1–D10, Tasks 1–10).
- Findings that shaped the plan:
  - No IC history is stored anywhere in the lake. The brief's "confidence from the trailing IC t-stat" therefore needs the pod's own signal journal (R1), plus an optional seed.
  - Stage 23's state machine is path dependent, so the Stat-Arb pod needs an explicit pair book (R6). Its fidelity to the Stage 23 backtest is proven by an equivalence test (R7).
  - `test_every_config_key_is_written_in_yaml` requires every pod YAML to list the new `systematic` / `statarb` keys (null where unused), as `pm: null` is listed today.
  - The mandate validator drops names by |weight| and by universe, which could break a pair's neutrality. The pod therefore refuses mandates where that could happen and closes pairs itself (R8, R9).
- Stopped here: the context guard reported 61% of the compaction point (Rule 7). Committed as part 1 with hand-off 1.
- Next: Task 1 (config), test-first.
