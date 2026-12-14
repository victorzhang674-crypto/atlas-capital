# Hand-off 1 — Stage 40 (Global Macro & Event-Driven pods) — 2026-12-14
- Original request (owner's words): "please plan, execute and audit stage 40."
- Stage / status: 40 — Global Macro & Event-Driven pods — IN PROGRESS (part 1 done: gate check + plan)
- Branch / worktree / last commit: `claude/frosty-nobel-043432` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/frosty-nobel-043432` · the commit "stage-40 (part 1): gate check and plan" (see `git log -1`; it holds this file)
- Done so far (with evidence):
  - Rule 4 gate: Stage 39 DONE (`stages/stage-39-quant-pods/verification.md` line 28: "ALL CRITERIA VERIFIED"); gate `uv run pytest -q` at `592ed13` (= `main`) → 8716 passed, 92 deselected, exit 0 (`artifacts/gate-pytest.txt`)
  - Stage folder created from `_template`; `plan.md` written (readings R1–R16, decisions D1–D11, Tasks 1–10); `worklog.md` started. No code written yet.
- Current position: plan.md Task 1 not started.
- Next steps, in order:
  1. (Done in part 1: `PROGRESS.md` shows Stage 40 `IN PROGRESS` and the Decisions log row for R1–R16 / D1–D11.)
  2. Execute plan.md Tasks 1–10 in order, test-first (red → green), logging each in `worklog.md`.
  3. Hand off again (Rule 7) whenever the context guard says so; commit `stage-40 (part k): …` first.
- Open problems / failing tests / suspicions: none yet. Design points to watch while implementing: the Event-Driven pod sends target weights (R1) with a new `PodMandate.max_weight` rule (D2); the event book must make re-drafting the same day idempotent (R15); every number of a view or a weight is computed by code, never by the PM model.
- Decisions taken and decisions still owed to the owner: readings R1–R16 / D1–D11 in plan.md (taken under the owner's standing "plan then execute" preference; record them in the Decisions log). None owed.
- Environment notes:
  - The worktree's venv exists (`uv sync --group dev` done this chat with `UV_CACHE_DIR=$TMPDIR/uv-cache-s40`). Run commands as `UV_CACHE_DIR=$TMPDIR/uv-cache-s40 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 uv run …`.
  - Gate output saved at `Planning/stages/stage-40-macro-event-pods/artifacts/gate-pytest.txt`.
  - See memory `atlas-sandbox-commands` for git push (`allowed_domains: github.com`), CI via `api.github.com`, main fast-forward through the Terminal panel, pre-commit env vars (`PRE_COMMIT_HOME=$TMPDIR/pre-commit`).
  - Key code to read first: `src/atlas/agents/pods/{base.py,mandate.py,fundamental_ls.py,registry.py}`, `src/atlas/quant/alpha/{tsmom.py,pead.py}`, `src/atlas/data/events/{base.py,pit.py,reactions.py}`, `src/atlas/orchestration/{research_graph.py,team.py,state.py}`, `tests/unit/agents/pods/{pod_world.py,pm_helpers.py,conftest.py}`, `tests/unit/quant/alpha/test_alpha_{tsmom,pead}.py`.
- Files to read first: Project.md, Planning/PROGRESS.md, brief.md, plan.md, worklog.md, this file.
- Not yet verified (must be re-run in the new chat before any DONE claim): everything of Stage 40 (no code yet). The gate result above was run in chat 1; the DONE claim needs the full verification in the chat that claims it.
