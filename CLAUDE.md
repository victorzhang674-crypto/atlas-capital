# Atlas Capital — instructions for the AI

The governing rules below are imported automatically. Follow them before and during **every** task.

@Project.md

## Where things are
- Overall plan: `Planning/01-master-roadmap.md` (design annex: `Planning/00-design-spec.md`)
- Process: `Planning/02-stage-protocol.md`
- Current status and handoff notes: `Planning/PROGRESS.md`
- Stage folders: `Planning/stages/stage-NN-<slug>/` (`brief.md`, `plan.md`, `worklog.md`, `verification.md`, `artifacts/`); all stage work is recorded there (Project.md Rule 2A). Template: `Planning/stages/_template/`

<!-- Stage 01 appends the engineering-conventions digest below this line. Keep the @Project.md import at the top. -->

## Engineering conventions (digest)
Full tables: `Planning/02-stage-protocol.md` §4–§5.

- **Commands:** `make install` (= `uv sync --group dev`), `make check` (= lint + format check + mypy + tests). Also `make test`, `lint`, `fmt`, `type`. `make test` and `make test-integration` run the test files in parallel (pytest-xdist, one file per worker); `make test` then runs the wall-clock budget tests (marker `timing`) alone; `uv run pytest -q` is the same suite, serial.
- **Layout:** code in `src/atlas/<package>/`; tests mirror it in `tests/unit/<package>/`; integration tests in `tests/integration/` marked `@pytest.mark.integration`.
- **Types:** Pydantic v2 for contracts that cross packages; `@dataclass(frozen=True)` for internal values. mypy is strict on `core`, `risk`, `accounting`, `execution`.
- **Units:** weights are fractions of NAV (0.05 = 5%, shorts negative); returns are simple daily unless named `log_`; `Decimal` for ledger, cash and fees; timezone-aware UTC datetimes, `date` for trading days. Docstrings state units.
- **Config and errors:** nothing hard-coded; limits and thresholds live in `config/*.yaml`, read through `AtlasConfig`. Custom exceptions in `atlas.core.errors`; never swallow an exception; failing safe means no new risk.
- **Randomness and logging:** every stochastic function takes `seed`/`rng`; log with structlog via `atlas.core.logging.get_logger`, carrying the `run_id`.

### Hard rules
- Never call `datetime.now()` outside `atlas.core.clock`.
- Strategy and agent code gets data only through `DataView` (point-in-time).
- No real network or LLM calls in unit tests: use fixtures and fakes; live tests are marked `live` / `llm` and deselected by default.
- Paper trading only; never add a live-money code path. Never commit secrets or print API keys.

## Stage workflow
Model roles (Project.md Rule 9), from Stage 41 on:

| Role | Model ID | Effort | Job |
|---|---|---|---|
| Orchestrator (the stage's main chat) | `claude-opus-5-6` | `xhigh` ("Extra"), ultracode mode (Rule 9.8) | Plans (`plan.md`), decides, advises, using workflows; never executes |
| Executor (`start_session`, `use_worktree: false`) | `claude-sonnet-5-6` | `medium` | Does the work; asks the orchestrator when stuck |
| Auditor (`start_session`, after the executors finish) | `claude-sonnet-5-6` | `high` | Audits the whole stage; re-runs the checks; `PASS` before `DONE` |

Every role chat confirms its own model and effort with `get_session` `"self"` first and states its role in the Rule 0 line.

1. Read `Project.md`; run the Rule 4 gate check (previous stage `DONE`, `uv run pytest -q` green; an executor runs the tests).
2. An executor copies `Planning/stages/_template/` into the stage folder; the orchestrator writes `plan.md` from `brief.md` and starts the executors at once.
3. Executors carry out the tasks in order, test-first (red → green → refactor), and log work in `worklog.md`.
4. Executors run `make check` plus the brief's Verify commands and record real output in `verification.md`; then the auditor audits and re-runs them, and writes its `#### Audit` block.
5. Only after the audit says `PASS`, an executor ticks the stage `DONE` in `PROGRESS.md` and commits `stage-NN: <title>`.
6. An executor does every git step and verifies it (Project.md Rule 6A): review the staged diff, commit, check `git status` / `git log`, merge into `main`, re-run `uv run pytest -q` and `make check` on the merged result, and record the hashes. Never ask the owner to run git.

Throughout: quality over convenience in every task (Project.md Rule 8). Obey `[context-guard]` messages at once. Keep working in the same chat until the guard says HAND OFF NOW (about 1 million tokens); a compaction before that is no reason for a new chat: check git and the stage files, then carry on. On HAND OFF NOW, commit at a safe boundary, write a hand-off file and start the new chat yourself with `start_session` (`user_asked`, `fresh`, `use_worktree: false`) (Project.md Rule 7). Under Rule 9.6 an executor's or auditor's continuation is started by the orchestrator, with the same model and effort.
