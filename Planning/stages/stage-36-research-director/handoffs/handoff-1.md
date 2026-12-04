# Hand-off 1 — Stage 36 Research Director & thesis registry — 2026-12-04

- **Original request (owner's words):** "help me to plan, execute and audit stage 36"
- **Stage / status:** 36 — Research Director & thesis registry — IN PROGRESS (part 1 done: gate, plan, Tasks 1–6)
- **Branch / worktree / last commit:** `claude/sad-wright-6184de` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/sad-wright-6184de` · see `git log -1` (commit message `stage-36 (part 1): plan, DSL, registry, review`)
- **Done so far (with evidence):**
  - `plan.md` written (decisions D1–D15, D3a refinements, Tasks 0–16); Tasks 1–6 ticked.
  - Task 1 config `agents.director` (`DirectorConfig`) + `ThesisError`; Task 2 DSL parser; Task 3 evaluator; Task 4 `context.py` (kill context from a `DataView`, entry share basis, events, metrics); Task 5 registry + native tables `theses` / `thesis_predictions` (memory and DuckDB backends, same tests); Task 6 `review.py` (triggers, `evaluate_daily`, `initial_review_due`).
  - `PYTHONPATH=$PWD/src <main checkout .venv>/bin/python -m pytest tests/unit/agents/thesis tests/unit/core -q` → 1355 passed; ruff check / format --check and `mypy src/atlas/agents/thesis src/atlas/core` clean.
  - Gate (Stage 35 DONE, full suite on a clean `git archive` of `278d121`): `artifacts/gate-pytest.txt` (check its last lines for `passed` and `exit 0`; if the file has no `exit` line the run was cut off: re-run it, see Environment notes).
- **Current position:** plan.md Task 7, step 1 (write the failing tests). Nothing half-way.
- **Next steps, in order:**
  1. Task 7: `src/atlas/agents/thesis/draft.py` (`DirectorDraft`), `checks.py` (D5 rules 1–6, `director_problems(draft, ...)`), `prediction.py` (`thesis_prediction`, quantile-implied confidence, id `pred_<ULID from digest(thesis id, version)>`); tests `test_director_checks.py`, `test_thesis_prediction.py`.
  2. Task 8: `src/atlas/agents/director.py` (`ResearchDirector(BaseAgent[DirectorDraft])`, deep tier, no tools) and prompt `src/atlas/agents/prompts/director.j2` (version 1); model on `src/atlas/agents/debate/debater.py` (inputs via `prepare`, evidence via `gather` = `debate_evidence(...)` items, `ctx.recall` for lessons + own episodes, `check_output` problems, `finalize` caps conviction).
  3. Task 9: `director_slot(...)` (publish → prediction → one memory episode last, `created_at = view.as_of.cutoff`), wire into `src/atlas/orchestration/team.py::research_team`; tests in `tests/unit/orchestration/` and `tests/unit/agents/thesis/`.
  4. Tasks 10–16 as in `plan.md` (render, replay package + CLI, live recordings on 3 tickers, docs, verification, audit, records and git).
- **Open problems / suspicions:**
  - Task 12 (live recording) needs `DEEPSEEK_API_KEY` (main checkout's `.env`, never print) and the main lake (`ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`); `allowed_domains: api.deepseek.com`. If either is missing the task is BLOCKED (Rule 1.4) unless the owner waives it. Pre-register the criterion (plan D13) in `worklog.md` BEFORE the live run.
  - D11: `atlas research AAPL --date …` must route past the existing `signal` / `pairs` sub-commands (custom Typer group class inserting a hidden `thesis` command); check Typer's `TyperGroup.parse_args` / `resolve_command`.
  - D12: the replay code now lives in tests helpers (`tests/unit/agents/research/recorded*.py`, `tests/unit/agents/debate/recorded_debate.py`); the CLI needs it in the package (`atlas.orchestration.replay`). Move it without changing the Stage 29–35 recorded tests' behaviour.
  - Tests in `tests/unit/agents/thesis/` use `fworld` / `nworld` fixtures from `conftest.py` (worlds from `tests/unit/agents/research/`).
- **Decisions taken / owed to the owner:** all decisions are in `plan.md` (D1–D15, D3a). The Decisions-log rows in `PROGRESS.md` are still to be written (Task 16): the DSL mirrors `price_above` / `metric_above`, the CLI routing, the quantile-implied prediction confidence, the revision keeps the entry. No owner question is open. Brief item "TradingAgents comparison" is optional (D14).
- **Environment notes:**
  - The worktree's venv exists (`.venv`, installed with `UV_CACHE_DIR=$TMPDIR/uv-cache-s36 uv sync --group dev`; log `$TMPDIR/uv-sync-s36.log`). For evidence runs use `UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 uv run …`. For quick red/green runs `PYTHONPATH=$PWD/src /Users/zzjsmacbookair/Projects/atlas-capital/.venv/bin/python -m pytest <tests> -q -p no:cacheprovider` works (worktree `src` wins) and also `…/.venv/bin/ruff` and `…/.venv/bin/mypy`.
  - Never `cd` into `Planning/stages/...` or a package folder in a Bash call (the shell keeps the directory); use absolute paths or `git -C`.
  - Gate re-run command (if needed): `G=$TMPDIR/gate36; rm -rf $G; mkdir -p $G; git archive 278d121 | tar -x -C $G; (cd $G && PYTHONPATH=$G/src LOKY_MAX_CPU_COUNT=4 <worktree>/.venv/bin/python -m pytest -q -p no:cacheprovider)`; ~13 min while other work runs.
  - Memory notes: `~/.claude/projects/-Users-zzjsmacbookair-Projects-atlas-capital/memory/atlas-sandbox-commands.md` (uv, network, git via the Terminal panel, merge into `main`).
- **Files to read first:** `Project.md`, `Planning/PROGRESS.md`, `Planning/stages/stage-36-research-director/{brief,plan,worklog}.md`, `src/atlas/agents/thesis/*.py`, `src/atlas/agents/debate/{debater,protocol,evidence}.py`, `src/atlas/orchestration/{team,research_graph,stubs}.py`, `src/atlas/agents/base.py`.
- **Not yet verified (must be re-run in the new chat before any DONE claim):** everything: `uv run pytest -q`, `make check`, `make test-integration`, the brief's Verify command, coverage and mutation of the new code. The 1355-test run above used the main checkout's interpreter, not `uv run`.
