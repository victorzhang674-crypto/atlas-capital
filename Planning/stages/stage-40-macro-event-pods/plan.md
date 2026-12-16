# Stage 40 — Global Macro & Event-Driven pods · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Kick-off (owner's words):** "please plan, execute and audit stage 40." (2026-12-14). Planned, executed and audited in one go (inline TDD, no subagents), as the owner prefers for every stage.
- **Gate check:** Stage 39 is DONE ([verification.md](../stage-39-quant-pods/verification.md) says ALL CRITERIA VERIFIED; `PROGRESS.md` box ticked). `uv run pytest -q` on the clean worktree at `592ed13` (= `main`): **8716 passed, 92 deselected, exit 0** (17 min 34 s, serial) (`artifacts/gate-pytest.txt`), 2026-12-14.

## Collisions with the overall plan
None. Spec §6 lists the Macro and Event PMs as deep-tier LLM agents emitting `PodProposal`; §7's `target_weights?` is open to any pod; §8 sets the universes (about 30 liquid ETFs; names with earnings in the next 10 days), the edges (macro regime + trend; pre-earnings drift + PEAD read by the LLM), the horizons (weeks–months; days), the cadences (weekly; event-based) and the risk budgets (20%; 10%); §3 principle 1 (LLMs judge, maths sizes, risk last) and principle 4 (a cheap screen before LLM spend) shape R1 and R6. Readings R1–R16 and decisions D1–D11 go to `PROGRESS.md › Decisions log`.

## Readings (where the brief leaves a choice)
- **R1 The Event-Driven pod sends target weights, not views.** The brief sizes its positions itself ("small position or none", "≤ 1.5% NAV each", "a hard exit at horizon"); a view would hand the size to Black-Litterman and the optimiser (Stages 41–42), where a 1.5% cap and a dated exit cannot be stated. So, like the Stat-Arb pod, it proposes `target_weights` (spec §7 `target_weights?`). Principle 1 still holds: the PM model only judges (direction, conviction, OPEN/SKIP); code turns that into a size with a fixed rule (R16), and the risk engine decides last. The Global Macro pod sends views (the brief: "outputs views on ETFs").
- **R2 "Within 60 days after" = 60 sessions.** Horizons are trading days throughout the project (`horizon_days`); 60 is the Stage 22 PEAD `decay_sessions`, after which the PEAD signal is zero. A drift trade is open only while the PEAD signal is live and closes at the latest 60 sessions after the reaction window.
- **R3 Shortability.** The lake has only the static `Instrument.is_shortable` flag ("borrow is checked by later stages"); there is no borrow-locate or easy-to-borrow source. The pod takes a `shortability` callable (symbol → borrow confirmed?) whose default answers "not confirmed": then shortability is uncertain and **no short is ever held through an earnings reaction**. A name with `is_shortable` false is never shorted at all. Backlog → Stage 60 (Alpaca's asset `easy_to_borrow` / `shortable` flags as the source).
- **R4 Estimated earnings dates.** In backtests the upcoming dates are mostly Stage 12 estimates (`source` `estimated`: last report + 52 weeks, a few days' error; Backlog note on Stage 12). The pod treats them as estimates: a short exits `estimate_margin_sessions` (3) sessions before the earliest plausible reaction, a long's hard exit is the latest plausible reaction session (estimate + margin). A scheduled (Yahoo) or actual date has no margin.
- **R5 Hard exits.** Each trade is opened with a dated hard exit (`exit_by`; the trade closes at the decision of that session, the fills at its close):
  - pre-event long (or a short whose borrow is confirmed): the reaction session of the event (BMO on D → D; AMC or unknown time on D → the next session; plus the estimate margin) — it captures the announcement;
  - pre-event short with uncertain shortability: the last session before the earliest plausible reaction (BMO or unknown on D → the session before D; AMC → D; minus the estimate margin); no trade when that is before the decision day;
  - post-event (drift) trade: `drift_horizon_sessions` (21, the PEAD model horizon) after entry, and never later than `post_event_sessions` (60) after the reaction window; a drift short with uncertain shortability also exits before the next earnings reaction (R3, R4).
  A trade past its `exit_by` exits at the next decision whatever the PM says; the PM may exit earlier (exits add no risk).
- **R6 LLM spend is bounded (principle 4).** Pre-event names (an earnings reaction expected 1..`pre_event_sessions` sessions ahead, in the universe, not traded or decided for that event) are ranked by a cheap deterministic score: the mean |CAR| of the name's last `reaction_history` (4) reactions (names whose earnings move them more first), ties by the nearer event, then ticker; at most `max_pre_event_names` (8) a decision. Each event is researched and decided **once** (OPEN or SKIP recorded in the event book). Post-event names (a live PEAD signal with confidence ≥ `min_pead_confidence`, the event not yet decided) are ranked by PEAD confidence, at most `max_post_event_names` (8).
- **R7 Lightweight research path.** A reduced LangGraph subgraph per symbol: the news, quant and technical analysts in parallel (all quick tier), then `join`, no debate and no Director; the fan-out over the symbols has the same concurrency bound and error policy as Stage 28. It returns each symbol's reports with their low-quality flags; a failed analyst drops the symbol (no report, so no open: fail safe). Built in `atlas.orchestration.light_research` (orchestration code, like Stage 28's graph; the brief's "reduced subgraph"); the real team (`light_research_team`) uses the Stage 35 slots and `DayInputs`.
- **R8 Event PM evidence.** Pre-event: the light research reports (summary, signals, risks, confidence; a flagged report marked as such), the event (date, time of day, source, estimated or not), the name's past reactions. Post-event: the PEAD signal (CAR, age, confidence), the reaction (gap, open-to-close, CAR), the latest news (`DataView.news`, `news_lookback_days`, `news_limit`). The PM answers OPEN or SKIP with a side and a conviction for each candidate, HOLD or EXIT for each live trade; a drift trade's side must be the PEAD direction (otherwise a problem for the repair turn).
- **R9 Global Macro slate.** Every ETF of the pod universe on the day: its trend (Stage 22 TSMOM: blend `b`, direction, `|b|`), its annualised vol (`quant.alpha.tsmom.vol_feature`), the macro economist's asset view on it (only from an outlook that passed its checks: Codex A8), whether it is held, and, for a listed hedge, its correlation to the equity benchmark. An ETF without a vol cannot be sized: listed as ineligible.
- **R10 Macro views by code.** The PM answers LONG, SHORT or NONE, a conviction in [0, 1] and a `hedge` flag per listed ETF. A view: `exp_return = side × sharpe_prior × vol × conviction` (annualised; the same prior as TSMOM, so a full-conviction view equals a unanimous trend), `confidence = conviction × trust` (trust of the PM agent, `default_trust` when unknown, capped at 1), `horizon_days = view_horizon_days` (63). NONE on a held ETF exits it.
- **R11 The trend-conflict rule.** A view whose side is against the ETF's trend when the trend is strong (`|b| ≥ strong_trend`, default 0.5: at least three of four lookbacks agree net) needs conviction ≥ `against_trend_min_conviction` (0.7). Code enforces it after the PM: a view that breaks it is dropped (a `pod_rule` clip; a held ETF then exits). An ETF with no trend row counts as no strong trend.
- **R12 Hedges.** `hedges` (default TLT, GLD, UUP) may carry the hedge flag. Code computes each one's correlation of daily returns with `fund.benchmark` (SPY) over `hedge_corr_window` (126) sessions; the flag stands only when that correlation is ≤ `hedge_max_corr` (0.0): a "hedge" that moves with equities is not one (2022). The proposal's rationale and details carry the note ("hedge TLT: 126-session correlation to SPY −0.31"). Hedge views obey every other rule (R11 included).
- **R13 Fail safe.** Macro PM `failed` or `low_quality`: no new views; a held ETF keeps a view only where its trend agrees with the held side (the trend's own numbers: TSMOM `exp_return_ann`, confidence `|b|`), else it exits; EXIT-type answers (NONE on a held ETF) of a low-quality answer still count. Event PM not `ok`: nothing opens; live trades run to their hard exits; EXITs count. Neither pod guesses.
- **R14 Regime input.** `PodContext.regime` (optional `RegimeState`) carries the day's regime (the orchestration computes it once a day); the macro pod computes `regime_at(view)` itself when it is absent, and shows "regime unavailable" on a `DataError`.
- **R15 Event cadence and state.** `rebalance: event`: `EventDrivenPod.triggers(view)` names why a decision is due (a hard exit today, pre-event names, fresh reactions); the orchestration (Stage 55) asks it every session. The event book (live trades and decided events, frozen, `to_dict`/`from_dict`, with a fingerprint of the pod settings) advances one decision at a time; re-drafting the same day starts from the book before that day; a day before the last one is refused.
- **R16 Sizing.** Pre-event: `w = ±pre_event_max_weight (0.005) × conviction`; drift trade: `w = ±post_event_max_weight (0.015) × conviction`; opens need conviction ≥ `min_conviction_open` (0.5). The mandate's new per-name cap `max_weight` (0.015) clips any weight above it (a second line).
- **Mandates** (spec §8; `max_gross` = risk budget × the 200% fund gross, as Stages 38–39): Global Macro long+short, `max_names` 30, `max_gross` 0.40, horizons 21–126 (weeks–months); Event-Driven long+short, `max_names` 40, `max_gross` 0.20, `max_weight` 0.015, horizons 1–63 (it sends no views).

## Decisions
- **D1 Config** (`atlas.core.config`): `PodMandate.max_weight: float | None` (None = no per-name cap; (0, 1]); `GlobalMacroPodConfig` (`strong_trend` 0.5, `against_trend_min_conviction` 0.7, `view_horizon_days` 63, `hedges`, `hedge_corr_window` 126, `hedge_max_corr` 0.0, `default_trust` 1.0, `memory_k` 3, `rationale_max_chars` 1500); `EventDrivenPodConfig` (`pre_event_sessions` 10, `post_event_sessions` 60, `drift_horizon_sessions` 21, `pre_event_max_weight` 0.005, `post_event_max_weight` 0.015, `min_conviction_open` 0.5, `min_pead_confidence` 0.2, `max_pre_event_names` 8, `max_post_event_names` 8, `reaction_history` 4, `estimate_margin_sessions` 3, `news_lookback_days` 7, `news_limit` 10, `memory_k` 3, `rationale_max_chars` 1500); `PodConfig.global_macro` / `.event_driven`; both YAMLs and `_default_pods()`; the pods refuse inconsistent settings (`post_event_max_weight` > mandate `max_weight`, a hedge outside the universe, a short-only or long-only mandate the rules cannot meet).
- **D2 Mandate** (`atlas.agents.pods.mandate`): rule `max_weight` after the horizon rule: a target weight beyond ±`max_weight` is set to the bound (clip logged); `mandate_violations` checks it; the property test (apply → no violations; idempotent) covers it.
- **D3 `PodContext.regime`** (optional, `RegimeState | None`).
- **D4 Global Macro rules** (`atlas.agents.pods.global_macro`, pure): `TrendRow`, `MacroSlate`/`build_macro_slate`, `hedge_correlations`, `against_strong_trend`, `macro_view`, `decide_macro` (proposal + clips, fail-safe path R13).
- **D5 `GlobalMacroPM`** (deep, prompt `pod_global_macro.j2`, output `MacroDraft{decisions[{etf, action LONG/SHORT/NONE, conviction, hedge, reason, evidence_ids}], rationale}`; checks: listed ETFs only, one each, all decided, cites its own trend item, a hedge flag only on a listed hedge, rationale length) and `GlobalMacroPod` (+ `global_macro_factory`).
- **D6 Light research** (`atlas.orchestration.light_research`): `LIGHT_ANALYSTS`, `LightTeam`, `build_light_research_graph(team, max_concurrency)` → `LightResearchGraph.run(symbols, day) -> LightResearch{reports: symbol → ResearchReports, failed: symbol → error}`; `light_research_team(lake, gateway, ...)`.
- **D7 Event rules** (`atlas.agents.pods.event_driven`, pure): `UpcomingEvent`, `reaction_session`, `last_session_before_reaction`, `EventTrade`, `EventBook` (frozen; `to_dict`/`from_dict`; fingerprint), `pre_event_candidates`, `post_event_candidates`, `trade_exit_by`, `size_of`, `decide_events`.
- **D8 `EventPM`** (deep, prompt `pod_event_driven.j2`, output `EventDraft{decisions[{ticker, action OPEN/SKIP/HOLD/EXIT, side, conviction, reason, evidence_ids}], rationale}`) and `EventDrivenPod` (+ `triggers`, `event_driven_factory`).
- **D9 Registry and API**: `default_factories` builds all five pods (`unimplemented` empty on the default config); package API, `docs/pods.md`.
- **D10 Determinism**: same (view, state, PM answers) → same proposal; proposal id `proposal_id_for(pod, day)`; FakeLLM answers in tests; the LLM cache replays a recorded run.
- **D11 Scope kept out**: Black-Litterman, optimisation, sizing beyond the pod's own rule (41–43); persisting the event book across processes (55/56; it serialises); pod stops on P&L (45/49); a borrow-data source (60).

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Config: pod settings, mandates, `max_weight`
- Files: `src/atlas/core/config.py`, `config/pods/global_macro.yaml`, `config/pods/event_driven.yaml` · tests `tests/unit/agents/pods/test_pod_config.py`
- [x] Failing tests: shipped files load the sections and mandates; defaults mirror the files; bounds rejected (bools, `strong_trend` > 1, `against_trend_min_conviction` > 1, empty or duplicate hedges, `max_weight` 0, `pre_event_max_weight` > `post_event_max_weight`, `drift_horizon_sessions` > `post_event_sessions`, windows < 1)
- [x] Run → FAIL; implement; run → PASS; `tests/unit/core/test_config.py` → PASS

### Task 2 — Mandate `max_weight` and `PodContext.regime`
- Files: `mandate.py`, `base.py` · tests `test_pod_mandate.py`, `test_pod_base.py`
- [x] Failing tests: a weight beyond the cap is set to ±cap with a clip; within the cap untouched; violations name it; property test extended; `regime` accepted and defaults to None
- [x] Run → FAIL; implement; run → PASS

### Task 3 — Global Macro rules
- Files: create `src/atlas/agents/pods/global_macro.py` · test `test_global_macro_rules.py`
- [x] Failing tests: slate (trend rows, vols, outlook views only from a passing outlook, held, ineligible without vol); hedge correlations (known values; window; a positive correlation drops the flag); the trend-conflict rule on each side and at the bounds (|b| = 0.5 exactly, conviction 0.7 exactly, weak trend, no trend row); view numbers (exp_return, confidence with trust and the cap, horizon); NONE on a held ETF exits; fail-safe path (trend fallback for holds that agree, exits otherwise, no opens; low-quality exits honoured); first decision per ETF counts
- [x] Run → FAIL; implement; run → PASS

### Task 4 — `GlobalMacroPM` and `GlobalMacroPod`
- Files: `global_macro.py`, prompt `src/atlas/agents/prompts/pod_global_macro.j2` · tests `test_global_macro_pm.py`, `test_global_macro_pod.py` (synthetic ETF lake with trends)
- [x] Failing tests: PM checks (each problem), evidence ids and texts, prompt renders (trend, views, hedges, regime, the rule stated), low-quality outlook withholds the views; pod: valid proposal offline (FakeLLM), inside the mandate (`mandate_violations == ()`), the trend-conflict rule enforced end to end (a 0.6 view against a strong trend dropped, 0.75 kept), hedge note, `PROPOSAL` audit event, deterministic, `LLMError` → fail safe, regime from the context or computed, refuses a missing `global_macro` section
- [x] Run → FAIL; implement; run → PASS

### Task 5 — Light research path
- Files: create `src/atlas/orchestration/light_research.py` · test `tests/unit/orchestration/test_light_research.py`
- [x] Failing tests: the three analysts run per symbol in parallel, no debate or Director node; reports in roster order with low-quality flags; a failing analyst drops only its symbol (error recorded); a wrong ticker/day is a dropped symbol; empty queue; the concurrency bound; `light_research_team` builds the three real analysts (quick tier) on a FakeLLM
- [x] Run → FAIL; implement; run → PASS

### Task 6 — Event rules and the event book
- Files: create `src/atlas/agents/pods/event_driven.py` · test `test_event_rules.py`
- [x] Failing tests: reaction session and last safe session for BMO / AMC / unknown, across weekends and holidays, with the estimate margin; pre-event candidates (window bounds 1 and 10 sessions, universe, already decided, ranking by mean |CAR|, cap); post-event candidates (live PEAD, min confidence, decided once, cap); exits at horizon (pre long, pre short, drift, drift short before the next earnings, the 60-session cap); sizing and the conviction threshold; `is_shortable` false → no short; event book serialise round trip, fingerprint refused, trimming of old decided events
- [x] Run → FAIL; implement; run → PASS

### Task 7 — `EventPM` and `EventDrivenPod`
- Files: `event_driven.py`, prompt `pod_event_driven.j2` · tests `test_event_pm.py`, `test_event_pod.py` (pod world + events and reactions)
- [x] Failing tests: PM checks (side against PEAD on a drift trade, unknown names, missing decisions, citations); pod: valid proposal offline (FakeLLM + fake light research), target weights only, every |w| ≤ 1.5%, inside the mandate; **event exits trigger at horizon** (a trade opened, the pod advanced session by session: present before, exited on its `exit_by` decision, for each trade kind); a short never held through earnings; `triggers`; same-day re-draft; a skipped day still exits overdue trades; `LLMError` → no opens, exits stand; research failure of a symbol → not opened; audit event; deterministic
- [x] Run → FAIL; implement; run → PASS

### Task 8 — Registry, package API, docs
- Files: `registry.py`, `__init__.py`, `docs/pods.md` · tests `test_pod_registry.py`, `test_pods_package.py`
- [x] Failing tests: `build_pods(AtlasConfig(), default_factories(gateway))` builds all five pods, `unimplemented == ()`; public API list
- [x] Run → FAIL; implement; run → PASS

### Task 9 — Real-lake smoke run (in-sample)
- [x] Both pods on the main lake (read-only) at in-sample decisions: deterministic parts (slate, trend, hedges, event candidates, exits) and the PMs on DeepSeek (live, a few cents; recorded through the LLM cache) — proposals inside the mandate, timings, spend. Output in `artifacts/`.

### Task 10 — Verification, audit, records
- [x] Brief's Verify `uv run pytest tests/unit/agents/pods -q`; `uv run pytest -q`; `make check`; `make test-integration`
- [x] Coverage of the new modules (100% target) and mutation testing (mutmut, as Stages 38–39)
- [x] Self-audit: the brief and spec §3, §6–§8 against the code (A-items in `worklog.md`, fixed test-first)
- [x] `verification.md`, `PROGRESS.md`, Decisions log, Backlog; commit `stage-40: Global Macro & Event-Driven pods`; merge into `main`; merged-result checks; push; CI
