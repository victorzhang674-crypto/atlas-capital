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

## 2026-12-03 — Part 2 start: state check
- New chat from [hand-off 1](handoffs/handoff-1.md) (Rule 7.6). Read `Project.md`, `PROGRESS.md`, the hand-off, `plan.md`, this log. Checked: branch `claude/stage-35-planning-audit-f2f629`, `git status` clean, `git log -1` = `9c69250 stage-35 (part 1): config, transcript contract, debate evidence`, `uv run pytest tests/unit/agents/debate -q` → 53 passed. CI on `9c69250` was still `in_progress` at the start (checked again later, see below). Mismatch found: `PROGRESS.md` still shows Stage 35 `NOT STARTED`; fixed with the stage records.

## 2026-12-03 — Task 4: labels, references and scoring (D3, D5, D12)
- Reviewed the untested drafts against D3/D5 first. Two defects in the draft rule "a later claim contests": (1) the bear speaks second in every round, so its final could contest the bull's final and its own final stood unanswerable — a structural bear bias in the balance; (2) an uncited rebuttal could contest (knock out) a cited claim, so uncited claims were not discounted in their effect on the other side. Chose (Rule 8.5) rounds as simultaneous units — only later-round, cited claims contest; only later-round concessions count — over the convenient draft rule. Recorded as plan D12. Also removed the draft's leftover `assert … or True`, and added `label_round`.
- Red: `test_debate_scoring.py` → ModuleNotFoundError (`atlas.agents.debate.scoring`). Green: `scoring.py` → debate tests 70 passed. New tests beyond the draft: same-round references/concessions do not act (bear's last word), earlier claims cannot contest later ones, uncited claims contest nothing, a red-team contest is lifted only by the *other* side conceding, empty transcript, both tie-break directions, `converged` with a claimless side.

## 2026-12-03 — Task 5: turn checks and validation (D4, D12)
- Red: `test_debate_turns.py` → ModuleNotFoundError. Green: `turns.py` (`turn_problems`, `validate_turn`; the draft's unused `visible_labels` dropped). Added rule: an opening or the critique must make at least one claim (rebuttals and finals may only concede). Tests added for it, for a side conceding a red-team claim, and for `validate_turn` with no claims and with strength ties (earlier claims stay).
- Ran: `uv run pytest tests/unit/agents/debate -q` → 83 passed; `ruff check` / `ruff format --check` clean on the package and tests (E741 `O` renamed `OP`, a `×` in a docstring written `*`); `mypy src/atlas/agents/debate` no issues.

## 2026-12-03 — Task 6: debater agents and prompts (D2)
- Red: `test_debaters.py` (14 tests) → ImportError (`BearDebater`). Green: `debater.py` (`Debater` base: required inputs checked in `prepare` before any LLM call, phase must fit the role, lessons only (`LESSONS`), `turn_problems` in `check_output`, speaker forced in `finalize`), `bull.py`, `bear.py`, `red_team.py`; prompts `debate_bull.j2`, `debate_bear.j2`, `debate_red_team.j2` (v1) with partials `_debate_rules.j2` (rewritten from the draft for D12: simultaneous rounds, only cited later-round contests count, a rebuttal/final may only concede, the red team's rules) and `_debate_turn.j2`; package exports.
- Two draft-test fixes: the summary line is "fundamental_analyst on AAA, confidence 0.8: …" (Task 3's tested format, not the draft's guess); the phase in the "cannot speak" error now reads lower case. mypy: `kinds=("lesson",)` needed the `MemoryKind` literal type (`LESSONS`).
- `tests/unit/agents/test_agents_prompting.py::test_every_shipped_partial_has_a_version_line` lists the shipped partials exactly; added the two new ones (inventory change, not a weakened check).
- Ran: `uv run pytest tests/unit/agents -q -n 4` → 1572 passed; ruff and mypy clean on the package.

## 2026-12-03 — Task 7: protocol state machine (D3–D5, D12)
- Red: `test_debate_protocol.py` (17 tests) → ImportError (`DebateProtocol`). Green: `protocol.py` from the draft with the hand-off's fixes (`DebateTurn` imported for `DebateResult.outputs`; the red team's questions reach only its target side, both when level — the target is kept in the debate state) and without the store (Task 8); `render.py` with `prompt_transcript` only (the Markdown renderer is Task 8).
- Finding while going green: a concession-only turn (allowed by my Task 5 rule for rebuttals/finals) is refused by Stage 26's citation check ("The output cites no evidence at all") and burns a repair turn. Chose not to weaken the framework check: every turn now makes at least one claim (`turn_problems`, prompt rules, tests updated; plan D12 amended). Early stop still works: conceding turns argue one point too.
- Test fix: `DebateResult.cost_usd` is not 0 with FakeLLM (the gateway prices its token counts); the test now checks the sum of the outputs' costs.
- Tests cover: default 7 turns (order of speakers and calls), simultaneous rounds (no prompt shows a same-round turn), questions routed (rival's latest + the red team's to its target only; both when level), `max_rounds` 1 and 3 shapes, early stop at round 2 of 3 (round 3 never asked for), convergence in the last round is not an early stop, one side conceding does not stop, uncited claims measurably discounted (same debate cited vs uncited: balance 0.5 vs 0.0, entry `low_quality`, `dropped_ids`, effective strength ×0.25, red-team target flips), a failing debater raises (no transcript), reports of another symbol refused before any call, macro outlook + sector tilt in the evidence, lessons reach the right debater, determinism, `prompt_transcript` text.
- Ran: `uv run pytest tests/unit/agents/debate -q` → 112 passed; ruff, format, mypy clean on the package.

## 2026-12-03 — Task 8: store and renderer (D7)
- Red: `test_debate_store.py`, `test_debate_render.py` → ImportError; storage inventory tests (`test_storage_db.py::test_views_are_not_persisted` lists the native tables, `test_storage_schema.py` the reserved names) extended with `debates` first → FAIL. Protocol test `test_a_finished_debate_is_stored_and_a_failed_one_is_not` → FAIL (no `store`).
- Green: `atlas.core.storage.db`: `DEBATES_TABLE`, `DEBATES_COLUMNS` (debate_id PK, run_id, ticker, as_of, balance, bull/bear points, red_team_target, early_stop_round, turns, transcript_json, created_at), DDL created in `Database.__init__`, `insert_debates` through `_append` (one transaction; duplicate id → `DataError`); `schema.RESERVED_TABLES` gains `debates`. `store.py` (`DebateStore` DuckDB or memory, thread-safe; `StoredDebate`; `debate_row` / `debate_from_row`); reads ordered by `created_at, debate_id` (the draft's `ORDER BY rowid` is not a stable DuckDB order). `render.render_transcript` (Markdown: score line, early stop, per-turn sections, "uncited, discounted" mark, low-quality note, removed ids). `DebateProtocol(store=…)` saves each finished transcript with the run's id; a failed debate stores nothing.
- mypy: `debate_from_row` takes `Mapping[Hashable, Any]` (pandas records).
- Ran: `uv run pytest tests/unit/agents/debate tests/unit/core/storage -q` → 327 passed; `ruff check .` clean, `ruff format --check .` 606 files, `mypy src/atlas` no issues (212 files).
- `make test` after Task 8 → main phase **6767 passed** in 177 s; the timing phase then stopped on one collection error: `tests/unit/orchestration/test_orchestration_debate.py`, the red Task 9 test file written while the suite ran (it imports `REPORT_TYPES`, not yet written). Expected red, not a regression; the file is left out of the part-2 commit.
