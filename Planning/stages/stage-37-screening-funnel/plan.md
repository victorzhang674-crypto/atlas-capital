# Stage 37 — Screening & research prioritisation funnel · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** DONE 2026-12-07 (part 1: plan, gate, drafts, [hand-off 1](handoffs/handoff-1.md); part 2: Tasks 1–11, [hand-off 2](handoffs/handoff-2.md); part 3: Tasks 12–14 records, [hand-off 3](handoffs/handoff-3.md) for the merge, push and CI)
- **Kick-off (owner's words):** "please help me to plan, execute and audit stage 37". Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 36 is DONE ([verification.md](../stage-36-research-director/verification.md) says ALL CRITERIA VERIFIED, twice: stage and follow-up). `uv run pytest -q` on the clean worktree at `8948c66` (= `main`): **7402 passed, 87 deselected, exit 0** (11 min 42 s, serial) (`artifacts/gate-pytest.txt`).

## Collisions with the overall plan
Roadmap row 37 (M, depends on 22, 36), spec §3.4 ("a cheap quant screen picks around 20–40 names a day for deep LLM research; LLM spend is capped by a budget per day and per run"), §5 step 5 (Screener, deterministic: new candidates, holdings due for review, triggered theses). One collision and three readings, all logged in `PROGRESS.md › Decisions log`:

- **C1 (collision) "Mandatory items are always included" vs "the budget is never exceeded".** Both hold whenever the mandatory names fit the day's budget. When they do not (many triggers on one day, or a tiny budget), both cannot hold. Spec §3.4 (rank 3) caps LLM spend; the brief (rank 5) ranks below it, and the Stage 24 gateway raises `BudgetExceeded` past the cap anyway, so queueing beyond it only makes the research fail half-way. Resolution (Rule 3): the budget is hard. Mandatory names are taken first, highest priority first, as many as the budget pays for; the rest go to the queue's `deferred` list (still mandatory, so they come back first the next day) and the audit event says so. No optional name is queued while a mandatory one is deferred. Mandatory names are **not** limited by `max_names_per_day` (a throughput cap of the brief's own rank: "always included" wins inside the budget).
- **R1 Holdings.** The book does not exist before Stages 49–55; the screen takes the held symbols as an input (`holdings`), and Stage 55 passes the book's names. Sources (b), (c) and the rotation apply to holdings only (brief); a thesis on a name not held is not researched for its triggers (its kill criteria are checked by code, Stage 36).
- **R2 "Triggers fired" and "review_due ≤ today" from the registry.** Stage 36's `evaluate_daily` (run before the screen in the fund day, step 2/5) writes the triggers into the registry: a `review` row (earnings, move beyond 2σ, unknown criterion) or a finished status (INVALIDATED, EXPIRED). The screen reads that state point in time instead of re-running the review: (b) = the holding's latest row is a `review` row, or its thesis is finished; (c) = an ACTIVE thesis whose latest row is its `published` row and whose `review_due` ≤ today. Both persist until the Director publishes a new version, so a name deferred today is still flagged tomorrow.
- **R3 "Estimated cost per deep-research name from the Stage 24 ledger averages".** `llm_usage` rows carry run, agent and step, not the symbol. A name's deep research is the five analysts, the three debaters and the Director; each Director run starts with exactly one first call (`step = round-1`, `attempt = 1`). So: cost per name = the paid cost (no cache hits) of those nine agents in the runs where the Director made paid first calls, divided by the number of those first calls, over the latest `lookback_names` names, times a safety `margin` (D5). The macro economist (one per day, not per name) is not part of it.

## Decisions

- **D1 Contracts** (`atlas.core.types.portfolio`, Pydantic, cross-package: Stage 55 reads them):
  - `ScreenSource` (StrEnum): `thesis_trigger`, `review_due`, `rotation`, `alpha_extreme`, `earnings`, `unusual_move`, `news_spike`;
  - `QueueReason{source, score∈[0,1], detail}`: one source's part of a name's priority;
  - `QueueItem{symbol, reasons[] (≥ 1, unique sources), priority ≥ 0, mandatory}`;
  - `ResearchQueue{as_of, items[], deferred[], cost_per_name_usd > 0, budget_usd ≥ 0, max_names, skipped_sources[]}` with validators: symbols unique across `items` and `deferred`; `deferred` are all mandatory; `items` are ordered mandatory first, then priority descending, then symbol; `len(items) × cost_per_name_usd ≤ budget_usd` (the budget rule is part of the contract: a queue that breaks it cannot be built); optional items ≤ `max_names` minus mandatory items; property `estimated_cost_usd`; `symbols`.
  - `EventType.SCREENING` in `atlas.core.audit`.
- **D2 Config** `config/fund.yaml › portfolio.screening` (`PortfolioConfig.screening`, `ScreeningConfig`, new top-level `portfolio` block for Stages 37–43): `universe` sp500; `max_names_per_day` 25; `review_cycle_days` 20 (sessions); `research_budget_usd` 2.5 (of the 5.0 daily LLM budget; the macro economist and later the pods and the IC need the rest); `mandatory` [thesis_trigger, review_due, rotation]; `weights` per source (thesis_trigger 3.0, review_due 2.0, rotation 1.5, alpha_extreme 1.0, earnings 1.0, unusual_move 1.0, news_spike 0.75; all ≥ 0); `alpha_decile` 0.1; `alpha_min_names` 20; `earnings_window_days` 10 (calendar, Event pod); `move_z` 3.0, `move_lookback` 63 sessions, `move_min_obs` 40, `move_min_names` 10; `news_z` 3.0, `news_lookback_days` 20, `news_min_articles` 5; `z_full` 6.0 (|z| at which a move / news score reaches 1); `cost` {`mode` ledger | fixed, `default_per_name_usd` 0.06, `margin` 1.25, `lookback_names` 50, `min_names` 5, `agents` (the nine), `first_step` round-1, `count_agent` research_director}. Bounds checked (e.g. `move_z` > 0, `alpha_decile` in (0, 0.5], `margin` ≥ 1, `mandatory` ⊂ sources, `count_agent` ∈ `agents`); `fund.yaml` equals the defaults and every key is commented.
- **D3 Priority = weighted sum.** `priority = Σ weights[source] × score` over a name's reasons; scores in [0, 1]:
  - `thesis_trigger` 1 (detail: the row's event and reasons);
  - `review_due` 1 (detail: the due date);
  - `rotation` min(age / `review_cycle_days`, 1), never researched = 1;
  - `alpha_extreme` 2·|pct − 0.5| with pct = (rank − 0.5) / n of the multi-factor `score` (top and bottom `alpha_decile` of the names scored: ⌊n · decile⌋ names each side, none when n < `alpha_min_names`), so ∈ [0.8, 1];
  - `earnings` 1 − d / (`earnings_window_days` + 1), d = calendar days from the view's day to the next known earnings date (0 ≤ d ≤ window);
  - `unusual_move` min(|z| / `z_full`, 1) when |z| > `move_z`;
  - `news_spike` min(z / `z_full`, 1) when z > `news_z` and today's count ≥ `news_min_articles`.
  Ties: priority, then symbol (deterministic).
- **D4 Selection.** `capacity = ⌊budget / cost⌋` names. Mandatory names (any reason in `mandatory`) by priority: the first `capacity` are queued, the rest `deferred`. Optional names by priority fill up to `min(max_names_per_day, capacity)` total names (never more than `capacity`; nothing optional when some mandatory name is deferred). A name researched today already (its latest thesis is of the day: a resumed run) is dropped from every source.
- **D5 Cost estimate and the day's budget.** `estimate_cost_per_name(ledger, cfg) -> CostEstimate{usd, names, source}`: mode `fixed` → `default_per_name_usd` (deterministic; backtests pin it, so a re-run gives the same queue: spec §3.3); mode `ledger` → R3 × `margin` when at least `min_names` names are found, else `default_per_name_usd` (never 0: a free replay run is not evidence of a free name). `day_budget_usd(cfg, ledger=None, billing_day=None, run_id=None)`: `research_budget_usd`, lowered to what is left of `llm.budgets.daily_usd` on the UTC billing day and of `per_run_usd` for the run when a ledger is given; never below 0.
- **D6 Rotation (fairness).** Holdings' age = sessions since the last research (the latest thesis version's `as_of`, point in time; never researched = ∞). With H holdings, C = `review_cycle_days`, q = ⌈H / C⌉ and k = ⌈H / q⌉ ≤ C: each day the q stalest holdings with age ≥ C − k get the `rotation` reason (mandatory by default), and any holding with age ≥ C gets it too. Claim (proved in the module docstring, tested by simulation): with a steady holding set and a budget that pays for the mandatory names, every holding is researched at least every C sessions, whatever the alpha, earnings, move and news candidates do. A holding researched for another reason counts as researched.
- **D7 Sources from data** (all through `DataView`, point in time; a source whose data is missing or broken (`DataError`) is skipped, named in `skipped_sources`, logged; the mandatory sources need only the registry):
  - holdings (b, c, rotation) from `ThesisRegistry.current(ticker, as_of=day)` (new `as_of` filter: rows whose `event_day` ≤ the day; a replayed registry may hold later rows);
  - alpha from an alpha frame (`MultiFactorModel().predict(view)` by default, or one the caller already has);
  - earnings from `DataView.events(names, horizon_days=window)` (event_type `earnings`, dated on or after the view's day);
  - unusual moves from `DataView.returns(names, move_lookback + 1)`: the last known session's return minus the cross-sectional median of that day (market move; raw return when fewer than `move_min_names` names have one), over the sample std (ddof 1) of the same residual over the previous `move_lookback` sessions (≥ `move_min_obs` observations);
  - news spikes from a new `DataView.news_volume(names, days)`: per name, articles in 24-hour buckets before the cutoff (bucket 0 = the last 24 hours), counted as `news_pit` counts them (tagged, roundups dropped unless the headline names the ticker, re-published copies dropped); z = (c₀ − μ) / √max(μ, 1), μ the mean of buckets 1..days−1 (Poisson scale).
- **D8 `screen(...)`** (`atlas.portfolio.screening`): `screen(view, *, registry, holdings, cost, budget_usd, alpha=None, audit=None) -> ResearchQueue`: gathers the candidates (D7), scores (D3), selects (D4), logs `screening.queue` with the counts, and records one `SCREENING` audit event (actor `screener`, payload: the queue, the cost estimate, the per-source candidate counts) when an `AuditLog` is given. Deterministic: same inputs, same queue.
- **D8a Notes from drafting (part 1).** `source_weights(config)` lives in `screening.py` (not on the config: `atlas.core.config` must not import `atlas.core.types` contracts it does not need). The move and news rules are split into pure functions (`move_z`, `unusual_moves(z, config, day)`, `news_spikes(volume, config)`) so their thresholds are tested on numbers, the `DataView` wrappers on the lake. The queue's `max_names` is the config's `max_names_per_day`; the contract checks optional names ≤ max(`max_names` − mandatory queued, 0). The budget message reads "the queue costs USD x (n x USD c), over the budget of USD b". Test news headlines must differ in words, not only in numbers (fuzzy dedup at ratio 92 would merge them).
- **D9 Scope kept out.** No CLI or graph node (Stage 55 wires the screen into the fund day); no pod logic; no change to `evaluate_daily`. Out-of-scope quality ideas go to the Backlog.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 0 — Gate and records
- [x] Venv installed; `uv run pytest -q` green on the clean worktree (`artifacts/gate-pytest.txt`); stage folder from the template; `worklog.md` entry; `PROGRESS.md` Stage 37 `IN PROGRESS`; Decisions log C1, R1–R3

### Task 1 — Contracts and audit event type (D1)
- Files: modify `src/atlas/core/types/portfolio.py`, `src/atlas/core/types/__init__.py`, `src/atlas/core/audit.py` · test `tests/unit/portfolio/test_screening_contract.py`
- [x] Failing tests: valid queue round-trips (JSON); empty queue; each validator refuses (duplicate symbol in items / across deferred, optional before mandatory, out of priority order, cost over budget, optional names over `max_names`, an optional item in `deferred`, empty reasons, repeated source, score outside [0, 1], negative priority); `estimated_cost_usd`; `EventType.SCREENING` → FAIL
- [x] Implement → PASS; public-API tests of `atlas.core.types` / audit updated

### Task 2 — Config `portfolio.screening` (D2)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml` · test `tests/unit/portfolio/test_screening_config.py`
- [x] Failing tests: defaults; each bound; `mandatory` names a known source; `count_agent` in `agents`; `fund.yaml` equals the defaults; every key commented → FAIL
- [x] Implement → PASS; config tests that list the top-level blocks updated

### Task 3 — Registry read point in time (D7)
- Files: modify `src/atlas/agents/thesis/registry.py` · test `tests/unit/agents/thesis/test_thesis_registry.py`
- [x] Failing tests (both stores): `current(t, as_of=d)` ignores rows whose `event_day` is after `d` (a later version, a later invalidation); `active(as_of=d)` likewise; no `as_of` = today's behaviour → FAIL
- [x] Implement → PASS

### Task 4 — News volume (D7)
- Files: modify `src/atlas/data/news/pit.py`, `src/atlas/data/news/__init__.py`, `src/atlas/data/view.py` · test `tests/unit/data/news/test_news_volume.py` (or next to the existing news tests)
- [x] Failing tests (hand-built articles): bucket edges (exactly 24 h before the cutoff goes to bucket 1; an article at the cutoff is unknown); roundups dropped unless the headline names the ticker; a re-published copy counted once; an edit (same id, later `available_at`) counted once; untagged names give zeros; counts equal `len(news_pit)` over the same window; blocked symbols left out; `DataError` without a news table → FAIL
- [x] Implement → PASS; `DataView` public-API test updated

### Task 5 — Priority and selection (D3, D4, C1) — the acceptance tests
- Files: create `src/atlas/portfolio/screening.py` · test `tests/unit/portfolio/test_screening.py`
- [x] Failing tests: priority is the weighted sum (hand-computed); mandatory names always queued while they fit (seeded random cases: 500 draws of candidates, weights, budgets, costs, `max_names`); budget never exceeded (same draws; also `capacity` 0, cost above the budget, cost exactly dividing it); C1 overflow → `deferred` holds the lowest-priority mandatory names and no optional name is queued; `max_names_per_day` caps optional names only; ties by symbol; a name with several reasons is one item → FAIL
- [x] Implement → PASS

### Task 6 — Rotation (D6) — fairness
- Files: modify `screening.py` · test `test_screening.py`
- [x] Failing tests: q and k for H ∈ {1, 5, 19, 20, 21, 40, 100}, C ∈ {1, 5, 20}; stalest-first; ties by symbol; a never-researched holding first; simulation over 250 sessions (seeded): H holdings, a budget paying for the mandatory names, a stream of high-priority alpha / move / news candidates that would otherwise fill every slot, random trigger days → the longest gap between researches of any holding ≤ C; a holding added mid-way is researched within C; with a budget that cannot pay for q names, the deferred names keep their claim and the gap is reported, not hidden → FAIL
- [x] Implement → PASS

### Task 7 — Cost estimate and the day's budget (D5)
- Files: modify `screening.py` · test `tests/unit/portfolio/test_screening_cost.py`
- [x] Failing tests (hand-built ledgers, memory and DuckDB): fixed mode; ledger mean over paid Director first calls; cache hits and repair calls are not names; the macro economist's spend is left out; runs without a paid Director first call are left out; `lookback_names` keeps the newest; fewer than `min_names` → default; margin applied; day budget lowered by today's spend and the run's spend, never negative → FAIL
- [x] Implement → PASS

### Task 8 — Sources from data (D7)
- Files: modify `screening.py` · test `tests/unit/portfolio/test_screening_sources.py`
- [x] Failing tests on small lakes: holdings states from the registry (trigger rows, finished theses, review due, not yet due, researched today, never researched, rows after the day ignored); alpha deciles (n below the minimum, ⌊n·d⌋, scores); earnings window edges and only `earnings`; a move of exactly `move_z` is not beyond it, a market-wide move is not unusual, too few observations → none; the decision day's own bar is never read (dirty lake); news spikes on a seeded burst; a missing table skips the source and names it → FAIL
- [x] Implement → PASS

### Task 9 — `screen` and the audit event (D8)
- Files: modify `screening.py`, `src/atlas/portfolio/__init__.py` · test `test_screening.py`
- [x] Failing tests: end to end on a small lake (each source shows up with its reason); the audit event (type, actor, payload = the queue, chain verifies); deterministic (twice the same queue); a broken source fails safe (queue still built, mandatory names kept); `holdings` empty → no mandatory names → FAIL
- [x] Implement → PASS; package `__all__` and public-API test

### Task 10 — Real-lake check (Rule 8)
- [x] `artifacts/real_lake_screen.py`: the screen on the main lake (read only) for 2024-05-01 and four other days, with the multi-factor alpha, holdings = a fixed list of 30 names, an in-memory registry with a few theses; record the queue, the per-source counts, the timings; sanity: about 20–40 names (spec §3.4), no name without a reason, mandatory first

### Task 11 — Docs, Backlog
- [x] `docs/screening.md` (sources, priority, selection, rotation proof, cost estimate, budget rule C1); Backlog: Stage 55 wiring (run `evaluate_daily` before the screen, pass the book), Stage 56 pin `cost.mode: fixed` in backtests

### Task 12 — Verification
- [x] `uv run pytest tests/unit/portfolio/test_screening.py -q` (brief), `uv run pytest -q`, `make check`, `make test-integration`; coverage of `portfolio/screening.py` and the new news code; mutation run on `screening.py`; secrets scan; artifacts saved

### Task 13 — Audit
- [x] Self-audit against brief, spec and Rule 8 (findings A1...), each defect fixed test-first: PIT audit of every source (no bar, event, article or registry row after the cutoff); budget/mandatory invariants; determinism; mutation survivors read; re-run Task 12 where code changed

### Task 14 — Records and git
- [ ] `verification.md`, `PROGRESS.md` (checkbox, handoff, Decisions log, Backlog); commit `stage-37: Screening & research prioritisation funnel`; merge into `main`; merged-result checks; push; CI (Rule 6A)
