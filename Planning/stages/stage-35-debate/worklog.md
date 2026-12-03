# Stage 35 — Bull / Bear / Red-team debate · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-03 — Kick-off, gate check, plan
- Owner's words: "help me to plan, execute and audit stage 35". Standing preference (memory): plan and execute in one go, no review pause, inline TDD, no subagents.
- Read `Project.md`, `CLAUDE.md`, `PROGRESS.md` (Stage 35 `NOT STARTED`; Stage 34 `DONE` 2026-12-02), the brief, spec §2/§5/§6/§7, roadmap rows 35–36, the Stage 36 brief (the Director takes "debate transcript + balance"), the Stage 28 graph (`research_graph.py`, `state.py`, `stubs.py`, `checkpoint.py`), the agent framework (`base.py`, `evidence.py`, `context.py`), the analysts' classes, the recorded fixtures of Stages 29–34 and the Backlog items routed to Stage 35 (Stage 29: wire the analysts, owner "Leave it to Stage 35"; Stages 30–32: report subclasses into the checkpoint allow-list, regime as input; Stage 33: shared `MacroOutlookCache`; Stage 34: one `QuantInputs` per day).
- Gate: Stage 34 `verification.md` says **ALL CRITERIA VERIFIED**. New worktree had no venv: `uv sync --group dev` (fresh `UV_CACHE_DIR`) → exit 0. Then `uv run pytest -q` at `379fd24` → see below.
- Wrote [plan.md](plan.md): decisions D1–D11 (the brief readings on `max_rounds` and early stop are recorded there and in the Decisions log), Tasks 1–15.
- Gate result: `uv run pytest -q` at `379fd24` → **6644 passed, 87 deselected, exit 0** in 8 min 51 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)). While it ran (no edits to `src/`/`tests/` during a recorded run), drafts of the later modules were written in the scratchpad; they are kept, untested, in [handoffs/drafts-1/](handoffs/drafts-1/).

## 2026-12-03 — Task 1: config `agents.debate` (D10)
- Red: `test_debate_config.py` → ImportError (no `DebateConfig`). Green: `DebateConfig` (`max_rounds` 2 in 1–5, `max_claims` 5 in 1–10, `uncited_weight` 0.25 in [0, 1), `key_points` 2 in 1–10 and ≤ `max_claims`, `memory_k` 3 in 0–20, `day_inputs_cache_days` 4 in 1–64), `AgentsConfig.debate`, `config/fund.yaml › agents.debate` with a comment per key.
- One test of mine was wrong: it expected `AtlasConfig()` to read `ATLAS__…` variables; overrides go through `load_config` (as every other config test does). Fixed the test, not the code.
- Ran: `uv run pytest tests/unit/agents/debate/test_debate_config.py tests/unit/core -q` → 1105 passed.

## 2026-12-03 — Task 2: transcript contract (D6)
- Red: `test_debate_contracts.py` → ImportError (`DebateEntry`). Green: `atlas.core.types.research` gains `DebatePhase`, `debate_balance(bull, bear)` (refuses negative counts), `DebateEntry` (speaker fits phase; openings in round 1, rebuttals from round 2), `DebateTranscript` (balance must equal `debate_balance` of the points; red team never a target; entries in protocol order, rounds not decreasing, at most one critique, critique and finals in the round after the exchange; `turns`). Exported from `atlas.core.types`.
- `tests/unit/core/types/test_types_roundtrip.py`: samples of the two new models added (`test_every_model_has_a_sample` requires one per model).
- Ran: debate + core tests → 1133 passed.

## 2026-12-03 — Task 3: debate evidence (D1)
- Red: `test_debate_evidence.py` → ModuleNotFoundError. Green: `atlas.agents.debate.evidence.debate_evidence` (ids/texts as plan D1; `[E:x]` → `(source x)`; subclass fields: technical timing/stop, news catalysts, sentiment scores and divergence; macro outlook, asset views, risks and the sector's tilt (case-insensitive); items stamped one microsecond before the cutoff; reports/outlook of another ticker or day and analyst names that cannot be an id refused with `DataError`). A signal name that cannot be written in an id, or repeats, falls back to its position, made unique even against a signal literally named like an index.
- Ran: `uv run pytest tests/unit/agents/debate -q` → 53 passed; `ruff check` clean, `ruff format --check` 591 files formatted, `mypy src/atlas` no issues (203 files); `make test` → 6698 passed + 3 timing passed, exit 0.
- Context guard at 60% → Rule 7 hand-off after this task ([handoffs/handoff-1.md](handoffs/handoff-1.md)).

### Files changed in part 1
- `src/atlas/core/config.py`, `config/fund.yaml` (Task 1)
- `src/atlas/core/types/research.py`, `src/atlas/core/types/__init__.py`, `tests/unit/core/types/test_types_roundtrip.py` (Task 2)
- new `src/atlas/agents/debate/__init__.py` (docstring only so far), `src/atlas/agents/debate/evidence.py` (Task 3)
- new `tests/unit/agents/debate/{debate_world.py,test_debate_config.py,test_debate_contracts.py,test_debate_evidence.py}`
