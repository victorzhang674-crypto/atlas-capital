# Stage 35 — Bull / Bear / Red-team debate · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS (part 1: Tasks 1–3, [hand-off 1](handoffs/handoff-1.md); part 2: Tasks 4–9, [hand-off 2](handoffs/handoff-2.md); part 3: Tasks 10–12, [hand-off 3](handoffs/handoff-3.md); part 4: Task 13 baseline, Task 14 audit A1–A5, coverage, mutation run, [hand-off 4](handoffs/handoff-4.md); part 5: mutation classification, final Task 13 run, Task 15 records and the stage commit, [hand-off 5](handoffs/handoff-5.md); part 6: merge into `main`, merged-result checks, push, CI) — stage **DONE** 2026-12-03 ([verification.md](verification.md))
- **Kick-off (owner's words):** "help me to plan, execute and audit stage 35". Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 34 is DONE ([verification.md](../stage-34-quant-analyst/verification.md) says ALL CRITERIA VERIFIED); `uv run pytest -q` on the clean worktree at `379fd24` → 6644 passed, 87 deselected, exit 0 in 8 min 51 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt), 2026-12-03)

## Collisions with the overall plan
None. Roadmap row 35 (M, depends on 29–34); spec §2 "Bull vs bear vs **red team**, evidence must be cited"; §5 step 7; §6 "Bull / Bear / Red Team | LLM debaters | quick | `DebateTurn`"; §7 lists `DebateTurn{speaker, claims[{text, evidence_ids, strength}], concessions[], questions_for_other_side[]}`, which `atlas.core.types.research` already holds unchanged (D6 adds the transcript around it, no field is added to `DebateTurn` or `Claim`).

Brief readings (no higher document says otherwise; recorded in the Decisions log):
- "`max_rounds` configurable (default 2 + red team)" with "round 1 openings → round 2 rebuttals → Red Team critique → round 3 final statements": `max_rounds` counts the Bull/Bear exchange rounds before the red team (1 = openings only; 2 = openings + one rebuttal round, the default); the red-team critique and one final round always follow. Default debate: 7 turns (2 openings, 2 rebuttals, 1 critique, 2 finals).
- "early stop if both sides concede on key points": checked after each rebuttal round; it ends the exchange early (the rebuttal rounds left are skipped). The red-team critique and the finals still run: a consensus is exactly what the red team is there to test. With the default `max_rounds` 2 there is no later rebuttal round to skip, so early stop only shortens debates configured with 3 or more rounds (recorded, not hidden).
- Task 4 "Integrate into the research subgraph from Stage 28 (replace the stubs)": the debate stub is replaced by the real debate, and the five research analysts are wired in as real `ResearchTeam` members (owner, 2026-11-18, Stage 29: "Leave it to Stage 35"; Backlog items from Stages 29–34). The director stays the Stage 28 stub (it is Stage 36's), adapted to take the transcript.

## Decisions

- **D1 What the debaters may cite: the analysts' reports, as evidence items.** The debate stress-tests "the analysts' combined picture", so its evidence base is the reports themselves (and the day's `MacroOutlook` when one is given). `debate_evidence(reports, outlook, as_of)` turns them into `Evidence` items, deterministically and in roster order:
  - `rpt:<analyst>:summary` — "<analyst> on <SYM> (confidence 0.xx): <summary>";
  - `rpt:<analyst>:sig:<signal>` — "<analyst> signal <name>: <DIRECTION>, strength 0.xx[, extra fields such as timing / suggested_stop_pct]; sources: <the signal's evidence ids>";
  - `rpt:<analyst>:risk:<n>` (1-based) — the risk text;
  - every extra list field of a report subclass (news `catalysts`, ...) as `rpt:<analyst>:<field>:<n>`, scalar extras (sentiment `sentiment_score`, `baseline_score`, ...) in the summary item;
  - `rpt:macro:outlook` (regime summary, growth, inflation, policy, credit, risk appetite, the tilt of the symbol's sector if any) and `rpt:macro:risk:<n>` when an outlook is given.
  Inline `[E:x]` tags inside report text are rewritten to `(source x)`, so the debaters cite only report items while the trail to the primary data stays readable. Items are timed one microsecond before the cutoff (every computed item's convention, Stage 34 D3). Rejected: giving the debaters tools to fetch new data (the debate would then argue over evidence no analyst checked, and the Director could not trace it); passing the analysts' primary evidence items through the graph (the graph carries reports only; the report items name their sources).
- **D2 Debaters.** `BullDebater`, `BearDebater`, `RedTeam` (`BaseAgent[DebateTurn]`, quick tier, no tools), prompts `debate_bull.j2`, `debate_bear.j2`, `debate_red_team.j2` with a shared partial `_debate_rules.j2` (claim labels, reference syntax, citation rules). Inputs: symbol, phase, round, the transcript so far (rendered with claim labels), the questions addressed to the speaker, the red team's target, recalled lessons. `gather` returns the debate evidence (D1). Each debater recalls **lessons** (Stage 27, `kinds=("lesson",)`) for "<role> debate on <SYM>" at the run's as-of, symbol-scoped.
- **D3 Claim labels and references (deterministic, no spec field added).** Every claim gets a label from its position: `BULL<round>.<n>`, `BEAR<round>.<n>`, `RED.<n>`. A claim that contests another writes `[C:<label>]` in its text; a concession must contain `[C:<label>]` of the claim it concedes. Parsed by regex; unknown labels are problems (repair turn) and are ignored by scoring.
- **D4 Turn checks and the citation discount.** `BaseAgent`'s citation check already flags uncited claims and unknown ids (one repair turn, then `low_quality`). `check_output` adds: speaker must be the agent's role; at most `max_claims` claims; no concessions or references in an opening; references and concessions name labels of the other side (the red team: either side's) that exist; the red team concedes nothing. Then the protocol's `validate_turn` (deterministic): forces the speaker, keeps the `max_claims` strongest claims (stable), strips unknown evidence ids from each claim (kept in the entry's `dropped_ids`). A claim left with no known id is **uncited**: its effective strength is `strength × uncited_weight` (default 0.25) and it never counts toward the balance.
- **D5 Scoring** (`atlas.agents.debate.scoring`, pure functions):
  - a claim of side S is **contested** when a later claim of the other side or of the red team references it, unless the other side conceded it (a concession wins);
  - side points = distinct (normalised text) cited claims of the side that are not contested;
  - `debate_balance = (bull_points − bear_points) / (bull_points + bear_points)` ∈ [-1, 1], 0 when both are 0 (the brief's count);
  - the side **winning** before the red team = the sign of the balance after the exchange rounds; a tie is broken by the sides' summed effective strength; still tied → the red team attacks both (`red_team_target = None`);
  - **key points** of a side = the `key_points` (default 2) claims of its latest turn with the highest effective strength; **early stop** when, after a rebuttal round, each side's latest turn concedes every key point of the other side's previous turn.
- **D12 Simultaneous rounds and cited contests (part 2 refinement of D3–D5).** Both sides of a round see only the rounds before it (the protocol shows each turn of round r the transcript up to round r−1; the finals see everything up to the critique). Scoring matches: only a claim or a concession of a *later round* acts on a claim, and only a **cited** claim contests. Why: with "a later claim" the bear, which speaks second in every round, could contest the bull's final while its own final stood unanswerable (a built-in bear bias in `debate_balance`, the Director's input); and an uncited rebuttal could knock out a cited point for free, which defeats "uncited claims are discounted". Turn checks add: every turn makes at least one claim (Stage 26's citation check refuses an output that cites nothing, so a conceding turn still argues one point; found in Task 7).
- **D13 Audit refinement of D3–D5 (Task 14, findings A2–A5; recorded in the Decisions log).** (1) A concession lifts only the conceding side's own contest; the red team's attack stands on a conceded claim (A2: the red team tests what both sides accept). (2) The red team may contest only the side it attacks: a turn check (repair turn) and `score_entries(..., red_team_target=)`, a required keyword, which ignores a red-team reference to the other side (A3). (3) Final statements score no point; they contest and concede (A4: nothing comes after them, so "uncontested" would be free; D5's "every final claim stands by construction" is withdrawn). (4) The copies of one claim (same normalised text) are one point: attacked, contested or conceded in any copy, in all (A5). Prompts `_debate_rules.j2` and the three debate templates go to v2 and the D11 fixture is recorded again under the same pre-registered criterion.
- **D6 Transcript contract** (`atlas.core.types.research`, crosses agents ↔ orchestration): `DebatePhase` (OPENING, REBUTTAL, CRITIQUE, FINAL); `DebateEntry{round, phase, turn: DebateTurn, low_quality, dropped_ids}`; `DebateTranscript{ticker, as_of, entries, red_team_target: DebateRole | None, early_stop_round: int | None, bull_points, bear_points, balance ∈ [-1, 1], evidence: tuple[str, ...]}` with a `turns` property. Validators: rounds non-decreasing, phases in protocol order, the critique a RED_TEAM turn. The balance stored equals the scoring of its entries (tested; the core type cannot import the scorer).
- **D7 Storage and rendering.** DuckDB native table `debates` (`debate_id` record ULID, `run_id`, `ticker`, `as_of`, `balance`, `bull_points`, `bear_points`, `transcript_json`, `created_at`), written through `Database.insert_debates` like `agent_runs`; `DebateStore` (DuckDB or memory, thread-safe). `render_transcript(t) -> str` gives Markdown for reports: one section per turn with labels, strengths, citations, an "uncited — discounted" mark, concessions, questions, and the score.
- **D8 Graph integration.** `DebateFn` returns a `DebateTranscript` (ticker and as_of checked like reports); `ResearchState.debate` holds it; `DirectorFn` gets it; `FundState` / `ResearchOutput` gain `debates: dict[Symbol, DebateTranscript]` (merge_keyed), written by `publish`. The stub debate builds a scored transcript; the stub director takes it. The checkpoint allow-list gains the analysts' report subclasses and their nested types (`TechnicalReport`, `TechnicalSignal`, `Timing`, `NewsReport`, `NewsCatalyst`, `Impact`, `SentimentReport`, `ScoreDivergence`, ...), found by visiting a declared list of report classes; a checkpoint round trip with real report subclasses and a transcript is tested.
- **D9 The real research team** (`atlas.orchestration.team`): `research_team(...)` returns a `ResearchTeam` whose analysts are the five Stage 29–34 agents (roster keys = agent names, as their reports state), each run as `agent.run(AgentContext(DataView(lake, task.as_of, config), memory=…, inputs={"symbol": …, "regime": …, "quant": …}))`; `DayInputs` computes the day's regime (`regime_at`) and `QuantInputs` (`load_quant_inputs`) once per decision day for every symbol (thread-safe, bounded LRU, kept out of the checkpointed state; a failure is cached for the day and re-raised to each consumer, as `MacroOutlookCache` does); the debate is the real protocol (optionally with a shared `MacroOutlookCache`); the director is the stub until Stage 36.
- **D10 Config** (`config/fund.yaml › agents.debate`): `max_rounds` 2 (1–5), `max_claims` 5 (1–10), `uncited_weight` 0.25 ([0, 1)), `key_points` 2 (≥1), `memory_k` 3 (≥0; 0 = no recall), `day_inputs_cache_days` 4 (≥1).
- **D11 Recorded fixture (quality, as Stages 29–34).** The debate on the five recorded AAPL 2024-05-01 reports (Stages 29, 30, 31, 32, 34), run live once on the quick tier, its cache exported to `tests/fixtures/recorded/stage-35-debate-aapl-2024-05-01/`, replayed offline. No macro outlook: the only recorded one is of 2020-03-16 (stale for 2024; the outlook path is tested with FakeLLM). **Pre-registered** in the worklog before recording. The acceptance test then runs the **whole research graph offline**: the five analysts replayed from their own fixtures, the debate replayed from its fixture, the stub director, producing the transcript and balance.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Config `agents.debate` (D10)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml` · test `tests/unit/agents/debate/test_debate_config.py`
- [x] Failing tests: defaults; bounds; `fund.yaml` equals the defaults; keys commented → run → FAIL
- [x] Implement → run → PASS

### Task 2 — Transcript contract (D6)
- Files: modify `src/atlas/core/types/research.py`, `src/atlas/core/types/__init__.py` · test `tests/unit/agents/debate/test_debate_contracts.py`
- [x] Failing tests: valid transcript; JSON round trip; balance bounds; phase order / round order / critique speaker rejected; `turns` → FAIL
- [x] Implement → PASS; core public-API list updated

### Task 3 — Debate evidence (D1)
- Files: create `src/atlas/agents/debate/__init__.py`, `evidence.py` · test `test_debate_evidence.py`
- [x] Failing tests: ids and texts hand-checked on a two-analyst world; subclass fields (technical timing/stop, news catalysts, sentiment scores); `[E:x]` rewritten; macro items incl. the sector tilt; stamped before the cutoff (`guard_evidence` passes); report of another ticker/day refused → FAIL
- [x] Implement → PASS

### Task 4 — Labels, references and scoring (D3, D5)
- Files: create `scoring.py` · test `test_debate_scoring.py`
- [x] Failing tests (hand-computed): labels; reference / concession parsing; contested vs conceded; uncited discount (effective strength, never in the balance); duplicates counted once; balance cases (all bull, all bear, tie, none); winning side with tie-break; key points; early-stop predicate → FAIL
- [x] Implement → PASS

### Task 5 — Turn checks and validation (D4)
- Files: create `turns.py` · test `test_debate_turns.py`
- [x] Failing tests: each `turn_problems` rule; `validate_turn` forces speaker, keeps strongest `max_claims` in order, strips unknown ids into `dropped_ids` → FAIL
- [x] Implement → PASS

### Task 6 — Debater agents and prompts (D2)
- Files: create `bull.py`, `bear.py`, `red_team.py`, `src/atlas/agents/prompts/debate_*.j2`, `_partials/_debate_rules.j2` · test `test_debaters.py`
- [x] Failing tests (FakeLLM): prompt holds the evidence lines, transcript labels, questions addressed to the speaker, target, lessons recalled (and none when `memory_k` 0); a bad turn gets one repair turn then `low_quality`; prompt versions → FAIL
- [x] Implement → PASS

### Task 7 — Protocol state machine (D3–D5)
- Files: create `protocol.py` · test `test_debate_protocol.py`
- [x] Failing tests (FakeLLM answering per request): default 7 turns in order; `max_rounds` 1 and 3; early stop after round 2 of 3; red-team target follows the balance; uncited claims measurably discounted end to end; transcript balance = rescoring; a failing debater fails the debate (no partial transcript); determinism → FAIL
- [x] Implement → PASS

### Task 8 — Store and renderer (D7)
- Files: create `store.py`, `render.py`; modify `src/atlas/core/storage/db.py`, `schema.py` · tests `test_debate_store.py`, `test_debate_render.py`, storage tests
- [x] Failing tests: DuckDB round trip and memory store; duplicate id refused; render golden text → FAIL
- [x] Implement → PASS

### Task 9 — Graph integration (D8)
- Files: modify `src/atlas/orchestration/{research_graph.py,state.py,stubs.py,checkpoint.py,__init__.py}`, `docs/orchestration.md` · tests in `tests/unit/orchestration/`
- [x] Failing tests: `debates` published; wrong ticker/as_of transcript drops the symbol; stub transcript scored; allow-list holds the subclasses; checkpoint round trip with real subclass reports and a transcript; existing Stage 28 tests adapted only where the signature changed → FAIL
- [x] Implement → PASS (whole `tests/unit/orchestration`)

### Task 10 — Real research team (D9)
- Files: create `src/atlas/orchestration/team.py` · test `tests/unit/orchestration/test_team.py`
- [x] Failing tests: roster and names; each analyst gets symbol / regime / quant of the day; `DayInputs` computes once per day across threads and re-raises a cached failure; a failing analyst drops only its symbol; graph run with FakeLLM agents → FAIL
- [x] Implement → PASS

### Task 11 — Recorded debate and the offline acceptance run (D11)
- Files: `Planning/stages/stage-35-debate/artifacts/record_debate.py`, `tests/fixtures/recorded/stage-35-debate-aapl-2024-05-01/`, tests `test_debate_recorded.py`, `tests/unit/orchestration/test_graph_recorded.py`
- [x] Pre-register the criterion in `worklog.md`
- [x] Record live (DeepSeek quick tier), export the cache; check the criterion
- [x] Replay test offline (no key, no provider); full graph offline from the six fixtures → PASS

### Task 12 — Docs, exports, Backlog
- [x] `docs/` page for the debate (or the agents page section); package `__all__` and public-API tests; Backlog items closed / added

### Task 13 — Verification
- [x] `uv run pytest tests/unit/agents/debate -q` (brief), `uv run pytest -q`, `make check`, `make test-integration`; coverage of the debate package; mutation run; secrets scan; artifacts saved (final run in part 5, after the audit fixes and the mutation tests)

### Task 14 — Audit
- [x] Self-audit against brief, spec and Rule 8 (findings A1…), each defect fixed test-first; re-run Task 13 (A1–A5 fixed; mutation survivors classified, part 5)

### Task 15 — Records and git
- [x] `verification.md`, `PROGRESS.md` (handoff, Decisions log, Backlog); commit `stage-35: Bull / Bear / Red-team debate`; merge into `main`; merged-result checks; push; CI (records and the stage commit done in part 5; merge, merged-result checks, push and CI in part 6)
