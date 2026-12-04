# Stage 36 — Research Director & thesis registry · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS (planned 2026-12-04; part 1: Tasks 0–6, [hand-off 1](handoffs/handoff-1.md); part 2: Tasks 7–9, [hand-off 2](handoffs/handoff-2.md))
- **Kick-off (owner's words):** "help me to plan, execute and audit stage 36". Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 35 is DONE ([verification.md](../stage-35-debate/verification.md) says ALL CRITERIA VERIFIED). `uv run pytest -q` on the clean worktree at `278d121`: **owed**, the worktree's venv was still installing when this plan was written; the result goes in `artifacts/gate-pytest.txt` and `worklog.md` before Task 1 starts.

## Collisions with the overall plan
None found against the roadmap (row 36, M, depends on 35, 27; completes M3) or spec §5 step 7, §6 "Research Director | LLM | deep | `InvestmentThesis`", §7 `InvestmentThesis`. Brief readings (recorded in the Decisions log):
- "6 analyst reports": the team has five analysts (fundamental, technical, news, sentiment, quant) and the macro economist, whose output is a `MacroOutlook`, not a report (Stage 35 D1). The Director reads the five reports and the day's `MacroOutlook` when one is given.
- The CLI `atlas research AAPL --date …` clashes with the existing `research` group, whose first argument is a sub-command (`signal`, `pairs`). Resolved in D11 without renaming either.
- The DSL lists five predicates. A SHORT thesis cannot say "wrong if the price rises above X" with `price_below` alone, so D1 adds the two mirrors (`price_above`, `metric_above`); no predicate of the brief changes meaning.
- Stage 04's ruling "thesis direction vs p50 → Stage 36" is applied in D5 (direction must agree with the sign of p50 beyond a band).
- Stage 53's brief owns the `predictions` table and the scoring; Stage 36 only emits `Prediction` records (D8).

## Decisions

- **D1 Kill-criteria DSL** (`atlas.agents.thesis.kill_criteria`, deterministic, no `eval`). Grammar: `name(arg, ...)`, one call per criterion string, whitespace free, case-sensitive names; arguments are decimal numbers, an ISO date or an identifier. Predicates:
  - `price_below(x)`, `price_above(x)`: the last close known at the evaluation day against `x` (price units; `x > 0`);
  - `drawdown_from_entry(pct)`: the adverse move from the entry price, direction aware (LONG: fall, SHORT: rise), as a fraction of NAV-free price: `pct` in (0, 1) is a fraction (0.15 = 15%), hit when the adverse move ≥ `pct`; undefined for a FLAT thesis (parse error: nothing to fall from);
  - `metric_below(name, x)`, `metric_above(name, x)`: a named point-in-time metric (D2) against `x`;
  - `date_passed(d)`: the evaluation day is strictly after `d`;
  - `event_occurred(type)`: an event of that type for the ticker (or a macro event of that type) with `available_at` before the cutoff and an event date after the thesis' entry day.
  Parsing returns frozen dataclasses (`PriceBelow`, ... ) with `text` (canonical form, the stored string normalised: numbers via `repr` of the `Decimal` value, `price_below(300)` ≡ `price_below(300.0)`) and `describe()`. Errors are `ThesisError` (a new `AtlasError` subclass in `atlas.core.errors`): unknown predicate, wrong arity, bad number (NaN, inf, negative price, pct outside (0, 1)), bad date, unknown event type, trailing text, nesting. Evaluation: `evaluate(criterion, context) -> CriterionResult{criterion, hit, observed, reason}`; `context` is a `KillContext` (frozen: `day`, `direction`, `entry_price`, `entry_day`, plus three callables `last_close()`, `metric(name)`, `events_since(entry_day)`), so the evaluator never touches storage and a test hands it numbers. A criterion whose data is missing is **not hit and reported `unknown`** with the reason (a gap must not silently kill a thesis nor silently keep it healthy: `unknown` is surfaced in the review report and counts as a review trigger).
- **D2 Metrics for `metric_*`.** The names are the entries of `DataView.fundamentals(symbol)` (Stage 13/16 ratios) plus `sentiment_score` (Stage 12 aggregate); `metric_catalog(view, symbol)` lists them and the Director's prompt shows the list, so a criterion names a metric that exists. Parse time checks only syntax; the validator (D5) checks the name against the catalog shown to the model.
- **D3 Registry** (`atlas.agents.thesis.registry`; DuckDB native table `theses`, memory store without a database, thread-safe, as `DebateStore`). One row per **version**: `thesis_id`, `version` (1, 2, ...), `ticker`, `as_of`, `status`, `entry_day`, `entry_price`, `review_due`, `review_reason`, `thesis_json`, `run_id`, `created_at`. A living thesis keeps its id across versions; `publish(thesis, entry_price, run_id)`:
  - no ACTIVE thesis on the ticker: version 1 under the thesis' id;
  - an ACTIVE one: the new thesis takes the old id, version n+1, and the old version's row is kept as history (status stays as it was: ACTIVE rows are superseded by version number, not mutated; `current(ticker)` returns the highest version);
  - **idempotent**: publishing the same (ticker, `as_of`) again returns the stored thesis, so a graph resumed after a kill does not write a second version.
  Lifecycle: ACTIVE → INVALIDATED | CLOSED | EXPIRED, terminal (a transition from a terminal state is `ThesisError`); each transition is a new row (same version, new status, `created_at`) so the table is an append-only audit trail. `close(thesis_id, reason, day)` is the explicit CLOSED path (the position is gone; Stage 43/49 call it). Schema through `Database.insert_theses`, `DEBATES_TABLE`-style constants, `schema.py` native-table list.
- **D3a Refinements made while executing Tasks 5–6 (part 1).** (1) The table has an `event_day` column (the decision day a row's event applies to; `created_at` is wall-clock and a backtest needs the day). (2) A revision (version n + 1) keeps the entry day and entry price of version 1: the position was entered once and a drawdown is measured from that entry, otherwise a stock falling a little every day, re-published every day, would never reach its drawdown. (3) The `earnings` review trigger counts events since the **version's** day (`thesis.as_of`), not since the entry, so a reviewed thesis is not due again for the same report; kill criterion `event_occurred` still counts since the entry. (4) An event counts as after the entry when its known time is after the entry day's 08:00 cutoff, or, date-only, when dated after the entry day (an after-the-close report on the entry day counts). (5) Prices are read in the entry's share basis (`atlas.agents.thesis.context`): a split after the entry must not look like a crash. (6) `evaluate_daily` writes a `review` row once per reason set.
- **D4 Triggers** (`review(thesis, context, day) -> ReviewReport`, daily, by code):
  1. **kill criterion hit** → status INVALIDATED (the transition is applied by `registry.evaluate_daily(day)`, which returns the reports; the thesis' `review_due` = day);
  2. **thesis age > horizon** (trading days from the entry day, `TradingCalendar.offset`) → EXPIRED;
  3. **earnings passed**: an `earnings` event for the ticker dated after the entry day and known → `review_due` = day, reason `earnings`;
  4. **price move > 2σ**: the cumulative simple return since the entry close beyond ±2σ where σ = (p90 − p10) / (2 × 1.2816) of the thesis' own distribution (the thesis states its own uncertainty; no volatility model is needed and the rule is deterministic) → `review_due` = day, reason `move_2sigma`.
  Order: kill beats expiry beats review. A review trigger does not change the status; it sets `review_due` and its reason (the Director re-runs the thesis on that day, D6). The initial `review_due` is the earlier of the next known earnings date after the entry and `entry + horizon` trading days.
- **D5 Director draft and validator.** `DirectorDraft` (`atlas.agents.thesis.draft`, Pydantic): `direction`, `exp_return` (`ReturnDistribution`), `horizon_days`, `conviction`, `catalysts`, `kill_criteria` (strings), `evidence` (cited report-item ids), `rationale` (cited prose, <= 1,200 characters), `divergence_note` (empty unless D5.3), `changes_from_prior` (empty without a prior thesis). The thesis' `id`, `ticker`, `as_of`, `status` are set by code, never by the model. `check_output` (one repair turn, then `low_quality`: conviction capped as Stage 26) enforces:
  1. p10 <= p50 <= p90 and p10 >= -1 (the contract); the width p90 - p10 within `agents.director` bounds `min_band`..`max_band` (0.01..1.5, config): a zero-width band claims certainty;
  2. direction vs p50: LONG needs p50 >= `edge_band`, SHORT p50 <= -`edge_band`, FLAT |p50| <= `edge_band` (default 0.005);
  3. conviction vs the debate: `conviction <= conviction_floor + conviction_slope * |balance|` (defaults 0.35 and 0.60, so a balanced debate caps conviction at 0.35, a one-sided one at 0.95); and a direction against the debate winner (LONG with balance <= -`against_balance`, SHORT with balance >= `against_balance`, default 0.3) needs a non-empty `divergence_note`. A non-empty note lifts both limits (the brief: "unless justified"); the note must cite;
  4. kill criteria: 1..`max_kill_criteria` (default 6), each parses (D1), at least one is a **hard stop** (`price_*` or `drawdown_from_entry`) and none is vacuous: `price_below(x)` for a LONG needs x below the last close, `price_above` for a SHORT above it, a `date_passed` date after the as-of, `metric_*` names in the catalog, no duplicate after normalisation;
  5. horizon within `min_horizon_days`..`max_horizon_days` (5..126) and catalysts dated after the as-of;
  6. evidence: every cited id is a known debate-evidence item (`rpt:*`), at least `min_evidence` (3) distinct ones, and the rationale cites (citation check of Stage 26).
- **D6 The Director agent** (`atlas.agents.director.ResearchDirector`, `BaseAgent[DirectorDraft]`, deep tier, no tools, prompt `director.j2`, version 1). Inputs: symbol, the five reports and the optional outlook as `rpt:*` evidence (reuse `debate_evidence`, Stage 35 D1), the transcript with claim labels and the balance, `last_close` and the metric catalog, up to `agents.director.memory_k` recalled lessons and the Director's own past episodes on the symbol (`MemoryKind` lesson + episode, point in time), and the existing ACTIVE thesis with its review report when a review is due (so a re-run revises: keep the kill criteria that still stand, say what changed in `changes_from_prior`). The prompt states the unit rules (simple returns over trading days, not annualised), the falsifiability rule and the D5 limits as numbers taken from config.
- **D7 Publishing** (`director_slot(...)`, the `DirectorFn` of the research graph, in `atlas.agents.director`): run the agent → build the `InvestmentThesis` (deterministic id `th_<ULID from digest(ticker, as_of)>`, as the stub does, so a replay equals the recording) → `registry.publish` → emit the `Prediction` (D8) → record **one** memory episode after publishing (brief; `agent="research_director"`, `situation_text` = the debate summary: the balance, each side's points, the top contested claim texts; `decision` = {direction, conviction, horizon_days, thesis_id}; `created_at` = `view.as_of.cutoff`, the decision moment; `symbol`, `run_id`) → return the thesis. Any failure raises: the graph drops the symbol (fail safe, nothing published on a failed run; the episode is written last, so a failed publish leaves no episode).
- **D8 Predictions.** `thesis_prediction(thesis, made_at)` -> `Prediction(source_agent="research_director", made_at=cutoff, target=ticker, horizon_days, forecast=Forecast(direction, confidence, returns=exp_return))`. `confidence` is the probability that the direction is right **implied by the stated quantiles**, not the conviction (conviction is a ranking score, not a probability): a monotone interpolation of the CDF through (p10, 0.10), (p50, 0.50), (p90, 0.90), flat beyond with tails at 0.02 / 0.98; LONG = P(r > 0), SHORT = P(r < 0), FLAT = P(|r| <= `edge_band`); clipped to [0.02, 0.98]. A prediction id is `pred_<ULID from digest(thesis id, version)>` (the contract's prefix is `pred`). Stored in the registry's companion table `thesis_predictions` (`prediction_id`, `thesis_id`, `version`, `prediction_json`), for Stage 53, which owns the `predictions` table and the scoring and reads these rows (no scoring here; Backlog note for Stage 53).
- **D9 Config** (`config/fund.yaml › agents.director`, `DirectorConfig`): `memory_k` 3, `max_kill_criteria` 6, `min_evidence` 3, `min_band` 0.01, `max_band` 1.5, `edge_band` 0.005, `conviction_floor` 0.35, `conviction_slope` 0.60, `against_balance` 0.3, `min_horizon_days` 5, `max_horizon_days` 126, `rationale_max_chars` 1200; the review thresholds `review_sigmas` 2.0 (> 0). Bounds checked; `fund.yaml` equals the defaults.
- **D10 The research graph and the team.** `research_team(...)` gains the real director (the Stage 28 stub stays as `stub_director`, used by stub teams); the `ResearchOutput`/`FundState` already carry `theses`. The director node runs after the debate as today. `DirectorFn` is unchanged (`task, reports, debate -> InvestmentThesis`), so the slot closes over the registry, memory, the day inputs' view and the outlook provider.
- **D11 CLI.** `atlas research AAPL --date 2024-05-01 [--replay] [--fixtures DIR] [--out DIR] [--no-html]` runs the graph for one symbol (the real team, the real director), prints the thesis with Rich (direction, distribution, conviction, horizon, catalysts, kill criteria with today's evaluation by code, evidence, the review report) and writes `research/<TICKER>-<date>/thesis.html` and `thesis.json` into `<lake>/runs/<run_id>/` (the brief's `data/runs/...`). Routing: `research_app` uses a Typer group class whose `parse_args` inserts the hidden command `thesis` when the first argument is neither a registered command nor an option, so `signal`, `pairs` and `--help` are unchanged and `atlas research thesis AAPL ...` works too. Exit codes as the group: 0 ok, 1 failed, 2 bad arguments (bad ticker/date, `--replay` without a recorded bundle for the pair). **Live** mode needs the lake and a key; **`--replay`** forces the LLM cache to `replay_only`, takes the data from the bundle's lake slices and needs no key and no lake (D12). `atlas research thesis AAPL --date ... --evaluate` re-evaluates the stored thesis' kill criteria and triggers for the day (read-only on the lake, writes status rows) so the daily evaluation is also reachable from the CLI.
- **D12 Recorded bundle and replay.** `tests/fixtures/recorded/stage-36-research-<ticker>-<date>/` holds `bundle.json` (the five analysts' source fixtures, as `SOURCES` in the Stage 35 recorder, and the debate fixture), the Director's `llm_cache.jsonl`, `expected_thesis.json`, `run.json`, `thesis.md`. For AAPL 2024-05-01 the six upstream fixtures already exist (Stages 29–35), so only the Director is recorded live; for two further tickers (D13) the five analysts and the debate are recorded live too into `stage-36-research-<ticker>-<date>/upstream/`. The replay code moves from the test helpers into the package (`atlas.orchestration.replay`: `replay_team(bundle_dir, config) -> ResearchTeam`, `load_bundle`), because the CLI needs it; the Stage 29–35 test helpers import it (no behaviour change; their tests must stay green). `--fixtures` defaults to `tests/fixtures/recorded` next to the installed repository, and replay is refused (exit 2, message) when the pair has no bundle.
- **D13 Live recording on three tickers (Task 12; Rule 8).** AAPL 2024-05-01 (upstream exists) and two more, chosen to differ in sector and regime so the criterion below is not an AAPL accident: **JPM 2024-05-01** (financials) and **XOM 2024-05-01** (energy). Pre-registered criterion (written in `worklog.md` before the live run, not edited after): each of the three runs (a) returns a thesis that passes the D5 validator without `low_quality` after at most one repair turn, (b) every kill criterion parses and evaluates to hit / not hit (never `unknown`) on the decision day and on the next 20 sessions using the main lake, (c) the thesis' direction and conviction obey D5.3 against the recorded debate, (d) total cost of the three live runs stays under the configured `llm.budgets` (the deep tier is the expensive one). A failed run is **not** re-rolled until it passes: it is recorded, the prompt is revised (version 2) for a stated reason, and the revision and both outcomes are logged. Needs `DEEPSEEK_API_KEY` and the main lake (`ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`); with either missing the task is `BLOCKED` (Rule 1.4) unless the owner waives it.
- **D14 Comparison with TradingAgents (brief, optional).** Not part of the acceptance. Done only if the package can be installed and run offline from the sandbox without any real account; otherwise recorded in the hand-off as not done, with the reason (Rule 1.6). No code depends on it.
- **D15 Scope kept out.** Position sizing, views for Black-Litterman (Stage 41), Director calibration from trust weights (Stage 54), settlement and scoring of predictions and of the memory episode (Stage 53), pod proposals (Stages 38–40): not here. The registry's `close()` is the hook for Stages 43/49.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 0 — Gate and records
- [x] Venv installed; `uv run pytest -q` green on the clean worktree (`artifacts/gate-pytest.txt`); `worklog.md` entry; `PROGRESS.md` Stage 36 `IN PROGRESS`

### Task 1 — Config `agents.director` and `ThesisError` (D9, D1)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml`, `src/atlas/core/errors.py` · test `tests/unit/agents/thesis/test_director_config.py`
- [x] Failing tests: defaults; bounds; `fund.yaml` equals the defaults; `ThesisError` is an `AtlasError` → FAIL
- [x] Implement → PASS; core errors / config public-API tests updated

### Task 2 — Kill-criteria DSL: parser (D1)
- Files: create `src/atlas/agents/thesis/__init__.py`, `kill_criteria.py` · test `test_kill_criteria_parse.py`
- [x] Failing tests: each predicate parses and normalises (`price_below(300)` ≡ `price_below( 300.0 )`); every error class (unknown name, arity, NaN/inf/negative, pct 0 and 1 and 1.5, bad date, trailing text, nesting, empty, huge input); round trip `parse(c.text) == c`; FLAT + `drawdown_from_entry` refused → FAIL
- [x] Implement → PASS

### Task 3 — Kill-criteria evaluator (D1)
- Files: modify `kill_criteria.py` · test `test_kill_criteria_eval.py`
- [x] Failing tests (hand-computed): each predicate at, just below and just above its threshold (strict vs non-strict stated); drawdown LONG vs SHORT; `date_passed` on the day itself (not passed) and the day after; `event_occurred` before / after the entry day; missing data → `unknown`, not hit; evaluation never calls a callable it does not need → FAIL
- [x] Implement → PASS

### Task 4 — `KillContext` from a `DataView` (D1, D2)
- Files: create `src/atlas/agents/thesis/context.py` · test `test_thesis_context.py`
- [x] Failing tests: last close is the last close **before the cutoff** (a bar of the as-of day itself is invisible: PIT); metric catalog = fundamentals + sentiment; events respect `available_at`; a blocked symbol raises as `DataView` does → FAIL
- [x] Implement → PASS

### Task 5 — Registry store and lifecycle (D3)
- Files: create `registry.py`; modify `src/atlas/core/storage/{db.py,schema.py}` · tests `test_thesis_registry.py`, storage tests
- [x] Failing tests: v1 then v2 keep the id; idempotent republish; transitions allowed and refused (terminal); append-only rows; `current`, `history`, `active()`; DuckDB round trip and memory store equal; thread safety (parallel publishes of different tickers); schema lists the new tables → FAIL
- [x] Implement → PASS

### Task 6 — Daily evaluation and triggers (D4)
- Files: create `src/atlas/agents/thesis/review.py` · test `test_thesis_review.py`
- [x] Failing tests (hand-computed σ from p10/p90): kill → INVALIDATED beats expiry beats review; age exactly = horizon is not expired, +1 is; earnings after entry → review; +2.01σ and -2.01σ reviews, 1.99σ not; `unknown` criteria → review; `evaluate_daily` idempotent per day; initial `review_due` rule → FAIL
- [x] Implement → PASS

### Task 7 — Draft contract, validator and `thesis_prediction` (D5, D8)
- Files: create `draft.py`, `checks.py`, `prediction.py` · tests `test_director_checks.py`, `test_thesis_prediction.py`
- [x] Failing tests: every D5 rule accepts / refuses at its boundary; the divergence note lifts the conviction cap and the against-the-debate rule; vacuous stops refused; prediction confidence on hand-computed quantile sets (LONG, SHORT, FLAT, degenerate widths, tails clipped); id deterministic → FAIL
- [x] Implement → PASS

### Task 8 — Director agent and prompt (D6)
- Files: create `src/atlas/agents/director.py`, `src/atlas/agents/prompts/director.j2` · test `test_director.py`
- [x] Failing tests (FakeLLM): prompt holds the evidence lines, transcript labels, balance, last close, metric catalog, lessons and own episodes recalled (none when `memory_k` 0), prior thesis and review report on a re-run; the prompt limits are the config numbers; a bad draft gets one repair turn then `low_quality` (conviction capped); the thesis id / status / as-of are not model output; tier is deep; prompt version → FAIL
- [x] Implement → PASS

### Task 9 — Director slot: publish, prediction, episode (D7, D10)
- Files: modify `src/atlas/agents/director.py`, `src/atlas/orchestration/team.py`, `__init__` exports · tests `test_director_slot.py`, `tests/unit/orchestration/test_team_director.py`
- [x] Failing tests: the slot publishes version 1 then a revision as version 2 of the same id; the prediction row exists; exactly one episode, recorded last with `created_at` = the cutoff and the decision fields; a failing agent publishes nothing and records nothing; resumed graph (same task twice) writes once; wrong ticker / as-of refused by the graph check; graph run with FakeLLM agents → FAIL
- [x] Implement → PASS (whole `tests/unit/orchestration` and `tests/unit/agents`)

### Task 10 — Rendering and report (D11)
- Files: create `src/atlas/agents/thesis/render.py` · test `test_thesis_render.py`
- [x] Failing tests: Rich table golden text; HTML golden (escaped content, no external resources, kill criteria with today's evaluation, evidence ids linked to their items); a thesis with no catalysts renders → FAIL
- [x] Implement → PASS

### Task 11 — Replay package and CLI (D11, D12)
- Files: create `src/atlas/orchestration/replay.py`; modify `src/atlas/cli/research_cmd.py`, `docs/` · tests `tests/unit/orchestration/test_replay.py`, `tests/unit/cli/test_research_thesis_cmd.py`
- [x] Failing tests: `atlas research AAPL --date ...` and `atlas research thesis AAPL ...` route alike; `signal` / `pairs` / `--help` unchanged; bad date / bad ticker exit 2; `--replay` without a bundle exit 2; `--replay` needs no key (env cleared) and no lake; `--evaluate`; outputs written under `runs/<run_id>/research/`; Stage 29–35 recorded tests still pass on the moved helpers → FAIL
- [x] Implement → PASS

### Task 12 — Live recordings (D12, D13)
- Files: `Planning/stages/stage-36-research-director/artifacts/record_director.py`, fixtures under `tests/fixtures/recorded/`, tests `test_director_recorded.py`
- [ ] Pre-register the criterion in `worklog.md` (D13 text, unedited)
- [ ] AAPL: Director live (deep tier) on the six recorded upstream fixtures; JPM and XOM: the whole team live; export the caches and lake slices; check the criterion; kill-criteria walk-forward of 20 sessions on the main lake
- [ ] Replay tests offline (no key, no provider) for all three; `atlas research AAPL --date 2024-05-01 --replay` outputs a complete thesis → PASS

### Task 13 — Docs, exports, Backlog
- [ ] `docs/` page (`docs/research-director.md`: DSL grammar, lifecycle, triggers, prediction mapping, CLI); package `__all__` and public-API tests; Backlog items closed / added (Stage 41 view mapping, Stage 53 settlement, Stage 54 calibration of `conviction`)

### Task 14 — Verification
- [ ] `uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay` (brief), `uv run pytest -q`, `make check`, `make test-integration`; coverage of `agents/thesis` and `director.py`; mutation run on the DSL, registry, review and checks; secrets scan; artifacts saved

### Task 15 — Audit
- [ ] Self-audit against brief, spec and Rule 8 (findings A1...), each defect fixed test-first; PIT audit of the kill-criteria context (no bar of the decision day, no event after the cutoff); idempotence audit (resume, double publish, double episode); re-run Task 14

### Task 16 — Records and git
- [ ] `verification.md`, `PROGRESS.md` (checkbox, handoff, Decisions log, Backlog; M3 complete); commit `stage-36: Research Director & thesis registry`; merge into `main`; merged-result checks; push; CI (Rule 6A)
