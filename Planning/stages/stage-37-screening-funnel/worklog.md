# Stage 37 — Screening & research prioritisation funnel · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-07 — Part 1: gate, plan, drafts, hand-off 1
- Kick-off (owner's words): "please help me to plan, execute and audit stage 37".
- Rule 0/4 gate: Stage 36 DONE, its `verification.md` says ALL CRITERIA VERIFIED (stage and follow-up). Venv created with `uv sync --group dev` (cache `uv-cache-s36`, exit 0). `uv run pytest -q` on the clean worktree at `8948c66` (= `main`): **7402 passed, 87 deselected, exit 0** in 11 min 42 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)).
- Read: brief, roadmap row 37, spec §3.4, §5 step 5, §7; the thesis registry / review / context (Stage 36), the cost ledger (Stage 24), alpha models (Stage 22), `DataView` news / events / returns, the audit log, the config plumbing.
- Wrote [plan.md](plan.md): collision C1 (budget vs mandatory: the budget is hard, spec §3.4 wins; overflow goes to `deferred`), readings R1–R3 (holdings as input; triggers and review-due read from registry rows; cost per name from Director first calls), decisions D1–D9, Tasks 0–14. C1 and R1–R3 logged in `PROGRESS.md › Decisions log`.
- Drafted, **not run and not verified**, in [handoffs/drafts/](handoffs/drafts/): contract code and tests, config code, `screening.py` (selection, rotation, sources, cost, budget, `screen`), the selection/rotation acceptance tests, the source tests and their lake (`screening_world.py`), the news-volume tests. They are a starting point for Tasks 1–9, to be applied test-first (red, then green); known fixes are listed in plan D8a and the hand-off.
- No code in `src/` or `tests/` changed in part 1.
- Stopped here: the context guard reported 60% of the compaction point (Rule 7). Next: [hand-off 1](handoffs/handoff-1.md).
