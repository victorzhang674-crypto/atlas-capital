# Stage 39 — Systematic & Stat-Arb pods · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Kick-off (owner's words):** "please plan, execute and audit stage 39." (2026-12-13). Planned, executed and audited in one go (inline TDD, no subagents), as the owner prefers for every stage.
- **Gate check:** Stage 38 is DONE ([verification.md](../stage-38-pod-framework/verification.md) says ALL CRITERIA VERIFIED; `PROGRESS.md` box ticked). `uv run pytest -q` on the clean worktree at `22bea36` (= `main`): **8533 passed, 92 deselected, exit 0** (12 min 04 s, serial) (`artifacts/gate-pytest.txt`), 2026-12-13.

## Collisions with the overall plan
None. Spec §6 says the Systematic and Stat-Arb pods are deterministic (no model tier) and emit `PodProposal`; spec §7's `target_weights?` is the Stat-Arb pod's channel (the brief: "`target_weights` provided directly rather than views"); spec §8 sets the universes (S&P 500; Stat-Arb pairs within sector), horizons (1–3 months; days–weeks), cadences (weekly; daily) and risk budgets (25%; 15%) used below. Readings R1–R10 and decisions D1–D10 are logged in `PROGRESS.md › Decisions log`.

## Readings (where the brief leaves a choice)
- **R1 Where the trailing IC comes from.** The Stage 22 model turns an IC history into the Grinold IC and the confidence (`reliability = clip(t_IC / t_full, 0, 1)`, the "capped" t-stat); nothing in the lake stores composite ICs. The pod keeps a **signal journal**: every scoring stores the day's cleaned component z-scores and the composite `z`. At a later decision the journal's ICs are computed point in time: the Spearman IC of each stored cross-section with the compounded simple return close(d) → close(d + h) (`h` = the model horizon, 21), read through the view, kept only when that label is known (`offset(d, h) < day`, Stage 22 `known_ic`). Same label as the Stage 22 research run (Stage 17 `forward_returns`). An optional `ic_seed` (an IC history from a research run, e.g. Stage 22's `ic_history_h21.csv`) fills dates the journal lacks, so a new pod need not wait months for its confidence; without enough known ICs (`ic_min_obs`) the Stage 22 prior applies (`ic_prior`, `prior_confidence`). The journal keeps `ic_window_months` + the label horizon and carries a fingerprint of the alpha and factor settings: a journal built under other settings is refused (`ConfigError`), never mixed in.
- **R2 Sector-neutral intent.** The composite is already sector-neutral (demeaned within sector, Stage 22). The selection keeps it so in names: each GICS sector gets a long quota and a short quota proportional to its scored names (largest remainder; at most half the sector's names on each side), so a sector carries as many longs as shorts when `n_long = n_short`. Names without a sector form their own group. Per-sector counts are reported. Net sector exposure in weights is the optimiser's job (Stage 42, spec §9 sector net ≤ ±15%).
- **R3 Hold band.** "Do not trade if the rank change is small" is a buffer on the within-sector rank: a held long stays while its long rank in its sector is ≤ `q + ceil(hold_band × q)` (q its sector's long quota) and its expected return is still positive; shorts mirror it from the bottom. New names fill the remaining slots best first. Default `hold_band` 0.5 (enter in the top 40, leave beyond about 60). A held name not scored today (no data) exits: no view without a score (fails safe).
- **R4 No edge, no view.** A name is selectable only on the side of its expected return, which must be non-zero, with confidence > 0. When the trailing IC is ≤ 0 the Grinold IC is floored at 0 (Stage 22): every expected return is 0, nothing is selectable and every held name exits (details `signal: off`). No special case: the same rule.
- **R5 Views of the Systematic pod.** `exp_return` = the Grinold annualised expected **residual** (sector-relative) return; `confidence` = coverage × reliability; `horizon_days` = the model horizon (21). The residual-return meaning is recorded for Stage 41 (Backlog line), which places the views.
- **R6 Stat-Arb live state.** Stage 23's state machine is path dependent (entries, stops, locks, parameters kept while open, breakdown re-tests every `breakdown_every` sessions from the formation). The pod keeps it as an explicit, frozen, serialisable **pair book** (`PairBook`: the formation day, sessions since it, and per pair the parameters in use, the state, the p-value, the parameters waiting for a flat moment), advanced one session at a time by a pure function of (book, the data known before the session). Formation on the first session of each month, exactly as the Stage 23 backtest. Missed sessions are replayed from one read of the view (bars through the session before each replayed one); a pod with no book, or one more than `warmup_months` behind, **cold-starts** by replaying from the first session of the month `warmup_months` before the decision month (default 10: a position open at that point would have time-stopped, `time_stop_mult × max_half_life` = 180 sessions). The book carries a fingerprint of `quant.statarb`; a book made under other settings is refused.
- **R7 Proof of fidelity to Stage 23.** Over the same window the pod's per-session open pairs and legs equal `pairs_backtest`'s, and its weights equal the backtest's targets scaled by `pod pair_gross / quant pair_gross` (an equivalence test on the planted-pairs lake).
- **R8 Stat-Arb sizing and the mandate.** Each open pair holds the pod's own `pair_gross` (default 0.0075 of NAV = `max_gross` 0.30 / `max_pairs` 40), `+g/2` long and `−g/2` short. The quant default (0.05) is the standalone backtest's. The pod refuses (`ConfigError`) a mandate under which the validator could break pair neutrality: both sides allowed, `max_names ≥ 2 × max_pairs`, `pair_gross × max_pairs ≤ max_gross`. So the mandate never clips a valid Stat-Arb proposal (a uniform `max_gross` scale would keep neutrality anyway).
- **R9 Pair stops, live.** Stage 23's exit, stop loss (|z| > `stop_z`), breakdown and time stop apply every session. Two pod rules join them, both closing the pair (both legs, never one) and locking it until the next formation: a leg that has left the pod universe (members on the session) and a leg the view blocks (no data). Each close is reported with its event.
- **R10 Cadence and configuration source.** The pods follow `Pod.is_due` (weekly / daily). The pods are built with their quant settings (`quant.alpha.multifactor`, `quant.statarb`) and refuse a view whose settings differ (`ConfigError`), so a state is never advanced under settings it was not made with. The pod universe must equal the model's universe.

- **R11 Stage 23 Backlog lines aimed at 39/58** (thin pairs edge after costs; β-neutral legs; cost-aware entry; keeping open pairs through reselection). Outside this brief's scope (Rule 2.4): the pod applies the Stage 23 rules exactly, which is what R7's equivalence test proves. Changing them is a strategy change, to be tested walk-forward and not tuned on 2017–2021. The Backlog lines stay pointed at Stage 58.

## Decisions
- **D1 Config** (`atlas.core.config`):
  - `SystematicPodConfig`: `n_long` 40, `n_short` 40 (≥ 1), `hold_band` 0.5 (in [0, 2]), `sector_balanced` true;
  - `StatArbPodConfig`: `pair_gross` 0.0075 (in (0, 1]), `warmup_months` 10 (1–36);
  - `PodConfig.systematic: SystematicPodConfig | None`, `PodConfig.statarb: StatArbPodConfig | None` (None for the other pods);
  - mandates (spec §8; `max_gross` = risk budget × the fund's 200% gross limit, as Stage 38 D2): Systematic long+short, `max_names` 80, `max_gross` 0.50, horizons 21–63; Stat-Arb long+short, `max_names` 80, `max_gross` 0.30, horizons 1–63 (it sends no views);
  - `config/pods/systematic.yaml` and `statarb.yaml` updated, every key commented; `_default_pods()` mirrors them (Stage 38 R9).
- **D2 Systematic rules** (`atlas.agents.pods.systematic`, pure functions): `sector_quotas(counts, n, cap)`; `select_side(...)`/`select_book(alpha, sectors, book, settings) -> Selection` (longs, shorts, kept by the band, entered, exited with reasons, per-sector counts); deterministic ties by ticker.
- **D3 Signal journal**: `SignalJournal` (frozen: fingerprint, entries day → frame of component and composite z), `record`, `trim`, `to_dict`/`from_dict`; `journal_ic_history(journal, view, horizon)` → IC history (columns = components + `composite`) of the entries whose labels are known; `merge_ic(seed, journal_ic)`.
- **D4 `SystematicFactorPod`**: `draft` = component panel (Stage 22 `component_frame`, optional factor cache) → IC history (journal + seed) → `MultiFactorModel.predict_components` → `select_book` → views; exits = held names not kept; journal updated with today's panel (idempotent per day); `ProposalReport.details` and `diagnostics()` carry the signal stats.
- **D5 Pair book engine** (`atlas.agents.pods.statarb`): `LivePair`, `PairBook` (frozen; `to_dict`/`from_dict`), `PairEvent` (Stage 23 events + `left_universe`, `no_data`), `advance(book, day, prices, members, sectors, cfg, periods) -> Advance` (new book, signals, events) — one session; `replay(book, sessions, ...)`.
- **D6 `StatArbPod`**: `draft` = read the view once → advance/replay the pair book to the day → target weights (pod `pair_gross`) → exits = held names without a weight; details carry every pair's legs and weights, the day's events, the formation; `diagnostics()`.
- **D7 Determinism.** Same (view, state, book) → same proposal; re-drafting the same day starts again from the state before that day (no double advance); proposal id = `proposal_id_for(pod, day)`.
- **D8 Diagnostics.** `Pod.diagnostics() -> Mapping[str, Any]` (JSON-able; the base returns an empty mapping; the two pods return the latest draft's signal stats).
- **D9 Registry.** `default_factories` adds `systematic_factory()` and `statarb_factory()` (no gateway needed); `registry.py` docstring updated.
- **D10 Scope kept out.** Persisting the pod state across processes (journal, pair book) is the orchestration's (Stage 55/56; the state serialises); no BL, sizing or optimisation (41–43); no pod stop on P&L (45/49).

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Config: pod settings and mandates
- Files: modify `src/atlas/core/config.py`, `config/pods/systematic.yaml`, `config/pods/statarb.yaml` · test `tests/unit/agents/pods/test_pod_config.py`
- [x] Failing tests: shipped files load the new sections and mandates; defaults mirror the files; bounds rejected (`n_long` 0, `hold_band` −0.1, `pair_gross` 0, `warmup_months` 0, bools)
- [x] Run → FAIL (no such fields)
- [x] Implement; run → PASS; run `tests/unit/core/test_config.py` → PASS

### Task 2 — Pod base: `diagnostics()`
- Files: modify `src/atlas/agents/pods/base.py` · test `tests/unit/agents/pods/test_pod_base.py`
- [x] Failing test: the base returns an empty mapping → FAIL → implement → PASS

### Task 3 — Systematic selection rules
- Files: create `src/atlas/agents/pods/systematic.py` · test `tests/unit/agents/pods/test_systematic_rules.py`
- [x] Failing tests: quotas (largest remainder, caps, unknown sector group, sums), top/bottom per sector, ties by ticker, side and edge rules (R4), hold band keeps a held name within the buffer and drops it beyond, a held name with a flipped or zero return exits, an unscored held name exits, quota overflow, `hold_band` 0 = no buffer; hypothesis property: never more than `n_long`/`n_short`, no name on both sides
- [x] Run → FAIL; implement; run → PASS
- [x] Turnover test (acceptance): a seeded sequence of noisy weekly alpha frames around a stable signal; names traded with `hold_band` 0.5 < with 0 (strictly), same seed

### Task 4 — Signal journal and point-in-time IC
- Files: `systematic.py` · test `tests/unit/agents/pods/test_systematic_journal.py`
- [x] Failing tests: record/trim/idempotent same-day record; serialise round trip; fingerprint mismatch refused; IC of a planted-signal journal ≈ the planted IC; an entry whose label is not known by the decision is left out (the boundary session both sides); seed merge (journal wins on a shared date); label = Stage 17 compounding (checked against `forward_returns`)
- [x] Run → FAIL; implement; run → PASS

### Task 5 — `SystematicFactorPod`
- Files: `systematic.py` · test `tests/unit/agents/pods/test_systematic_pod.py` (the Stage 22 equity world, `min_names` 5)
- [x] Failing tests: views equal the model's frame for the selected names (exp_return, confidence, horizon 21); proposal inside the mandate (`mandate_violations == ()`); deterministic (two pods, same view → equal proposals; re-draft same day → equal, journal unchanged); held names not selected exit; confidence from the journal's IC t-stat once enough ICs are known, prior before; signal off when the trailing IC ≤ 0 (seeded); refuses a view with other settings and a universe mismatch; `diagnostics()` and the report details; audit event with an `AuditLog`
- [x] Run → FAIL; implement; run → PASS

### Task 6 — Pair book engine
- Files: create `src/atlas/agents/pods/statarb.py` · test `tests/unit/agents/pods/test_statarb_engine.py`
- [x] Failing tests: formation only on a month's first session; deselect closes an open pair; reselected open pair keeps its parameters until flat; breakdown re-test schedule; entry/exit/stop/time-stop via the Stage 23 `step`; left-universe and no-data closes lock the pair; serialise round trip; fingerprint mismatch refused
- [x] Equivalence (R7): replaying the planted-pairs lake over three formations gives, session by session, the open pairs and legs of `pairs_backtest` and its targets × the size ratio
- [x] Run → FAIL; implement; run → PASS

### Task 7 — `StatArbPod`
- Files: `statarb.py` · test `tests/unit/agents/pods/test_statarb_pod.py`
- [x] Failing tests: target weights only (no views), dollar-neutral per pair (each pair's legs `±g/2`, weights = sum of pair legs, net 0) on every session of a run (acceptance); held names without a weight exit; deterministic: two cold pods → equal; a pod advanced daily from the warm start = a cold pod; re-draft same day = same; a gap of sessions is replayed; a book dated after the day is refused; config guards (sides, `max_names`, `pair_gross × max_pairs`, universe, settings mismatch); `diagnostics()`, details, audit
- [x] Run → FAIL; implement; run → PASS

### Task 8 — Registry, package API, docs
- Files: `registry.py`, `__init__.py`, `docs/pods.md` · tests `test_pod_registry.py`, `test_pods_package.py`
- [ ] Failing tests: `build_pods(AtlasConfig(), default_factories(gateway))` builds the three pods (the two macro/event pods stay `unimplemented`); public API list
- [ ] Run → FAIL; implement; run → PASS

### Task 9 — Real-lake smoke run (in-sample)
- [ ] Both pods on the main lake at one in-sample decision (2021-06-01 or the nearest session; `ATLAS__DATA__LAKE_PATH` read-only): proposals inside the mandate, timings, the signal stats; and the Systematic pod's turnover with and without the hold band over consecutive weekly decisions in 2020–2021 (in-sample only). Output in `artifacts/`.

### Task 10 — Verification, audit, records
- [ ] Brief's Verify `uv run pytest tests/unit/agents/pods -q`; `uv run pytest -q`; `make check`; `make test-integration`
- [ ] Coverage of the two new modules (100% target) and mutation testing (mutmut, as Stage 38)
- [ ] Self-audit: re-read the brief and spec §6–§8 against the code (A-items in `worklog.md`, fixed test-first)
- [ ] `verification.md`, `PROGRESS.md`, Decisions log, Backlog; commit `stage-39: Systematic & Stat-Arb pods`; merge into `main`; merged-result checks; push; CI
