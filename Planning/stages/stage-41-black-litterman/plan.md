# Stage 41 — Views → Black-Litterman posterior · Plan

> **v2 — final** (2026-12-16, orchestrator part 2). It replaces v1, which a read-only review found to have 4 blockers and 39 other findings. Every finding is decided in [§ Review of v1](#review-of-v1--decisions-findings-143). The raw review is in `artifacts/plan-review/journal.jsonl`, and v1 is in git (`4426af6`).
>
> **v2.1 amendment** (2026-12-17, orchestrator part 3): decision D10 after the first Task 8 smoke run. `sector_relative` rows are market-hedged too (R7 amended), T3 is restated for the new row, and checks S1–S3 are pre-registered before the re-run. See [§ Amendment v2.1](#amendment-v21--task-8-decision-d10-2026-12-17).
>
> **v2.2 amendment** (2026-12-17, orchestrator part 3): decision D11 after run 2. The T1 mean, T2 and S2 failures are recorded FAILED as pre-registered and accepted with their mechanism (S1 proves exactly that the stock pods carry no market information), and R10 is corrected. See [§ Amendment v2.2](#amendment-v22--task-8-decision-d11-2026-12-17).

> **v2.3 amendment** (2026-12-17, orchestrator part 4): the audit is PASS except R3(c), with five minor findings. Decision D12 covers them, together with R3(c): He & Litterman's 1999 paper prints no w\* numbers, and a published MathWorks reproduction of view 1 is added as an external check. The new work is Task 10. See [§ Amendment v2.3](#amendment-v23--audit-findings-and-r3c-decision-d12-2026-12-17).

- **Brief:** [brief.md](brief.md)
- **Status:** DONE (2026-12-17, on the orchestrator's decision under Rule 9.5.5, after the audit and re-audit PASS)
- **Kick-off (owner's words):** "please plan, execute and audit stage 41" (2026-12-16). When the model-roles rule was being written: "Wait, then use roles" (2026-12-16). On continuing part 2: "please continue with the work until completion". Planned, executed and audited in one go, with no review pause (`Project.md` Rule 9.5.2).
- **Roles (`Project.md` Rule 9):**
  - **Orchestrator.** Part 1 was chat "Stage 41 plan, execute, audit" (`local_29a1156c-dc7c-4196-ac30-ae21525a7c5c`), which wrote v1 and the review. Part 2 is chat "Continue Stage 41 (part 2) — orchestrator" (`local_5dd0ee08-5503-4f29-8a84-39a65f5ae9d7`), `claude-opus-5-5`, `xhigh` (confirmed with `get_session` "self", 2026-12-16), which wrote this v2. The orchestrator plans, decides and advises, and executes nothing.
  - **Executor.** One `start_session` chat (`claude-sonnet-5-5`, `medium`, `use_worktree: false`, this worktree) does Task 0b, then Tasks 1–9 in order. It asks the orchestrator with `SendMessage` (to `local_5dd0ee08-5503-4f29-8a84-39a65f5ae9d7`, or to whichever orchestrator continuation is named later) instead of guessing.
  - **Auditor.** One `start_session` chat (`claude-sonnet-5-5`, `high`), started once the executor reports Task 9 done, committed and pushed.
- **Gate check (Rule 4, Rule 9.5.1):**
  - Stage 40 is `DONE`. The `PROGRESS.md` box is ticked, and [stage-40 verification.md](../stage-40-macro-event-pods/verification.md) says ALL CRITERIA VERIFIED.
  - Gate of record: the executor's `uv run pytest -q` on `43612e5` gave **9139 passed, 92 deselected, exit 0** (`artifacts/gate-pytest-43612e5.txt`, committed in `4426af6`).
  - Afterwards, the executor's first launch, which it thought had been killed, finished: also green (9139 passed, 92 deselected, exit 0, 908.85 s). It then overwrote the committed file. The two runs overlapped in time.
  - **Orchestrator decision: the gate stands and no solo re-run is needed.** Both runs are full-suite runs of the same commit and both are green. Overlap can only add load, which makes the timing tests *more* likely to fail. It cannot make a failing test pass. The full suite runs again in Task 9, in the audit and on the merged result. The orchestrator confirms the gate.
  - **Deviation (finding 12):** the template was copied and v1 was written before the gate of record had run. This is recorded in the worklog (Task 0b).
- **Pre-rule leftover (disclosed):** before Rule 9 applied, the part-1 orchestrator drafted `artifacts/reference/he_litterman_reference.py` (not run). The executor owns it from Task 3.

## Collisions with the overall plan, and readings of the brief
No collision with the roadmap or the spec. They agree with the brief: spec §1.3 ("LLM convictions become calibrated views that feed a Black-Litterman / mean-variance optimiser"), §3 principle 1 (maths decides size), principle 6 (fail safe, no new risk), §5 step 10, §9 (beta band −0.10…+0.30, net −10…+40%) and §10 (trust weights feed the BL view confidence). `ExpectedReturns` is a new contract next to spec §7's (an extension, as Stage 37 added `ResearchQueue`).

Some readings go beyond the brief's literal words. Each one gets its own Decisions-log row (finding 11). Rule 3 ranks the brief (5) above Backlog notes (7), so each reading rests on the brief's own text plus spec §3 and Rule 8.3, not on a Backlog note:
- **R7 (view basis per pod).** The brief says "absolute views per ticker from each pod". Every view stays a view on its own ticker. Each is placed on the basis its pod forecasts: Fundamental total returns are converted to market-hedged alphas, and the Systematic residuals are placed against the sector mean. Reason: the brief's own default prior is "zero-alpha … for the market-neutral book". Placing total returns as plain e_i rows on a zero-alpha prior makes BL forecast a market rally from the pods' long bias. In the review's simulation, every no-view name got μ of +2.2% to +8.8%, with corr(μ, β) = 1.000. That is a market bet no pod proposed (spec §3.6; the §9 beta band). The literal plain row stays available as basis `excess`, so the owner can switch a pod back in config.
- **R5 / R9 (`max_confidence`).** The brief's task 2, "100% confidence → posterior equals the view", is a property of the Idzorek mapping. It is built and tested at the maths level (Task 4). Pods send c = 1 often: `min(1, conviction × trust)` caps, and the Systematic reliability is 1 in every week of 2020. That 1 means "at least full", not "certain". So the BL entry point caps confidence at `max_confidence` (0.95), and no LLM output becomes an exact constraint. Trust scales the confidence linearly, which is the brief's literal "scales the confidence" and the house convention.
- **R6 (momentum tilt).** The brief pairs the tilt with the zero-alpha default. The tilt is also applied in equilibrium mode (configurable, `momentum_ic: 0` turns it off), because a prior signal does not depend on the prior's mean. Default IC 0.01 at the 21-session horizon. The project's in-sample IC of `momentum_12_1` is −0.023 (Stage 22, weight 0 by owner decision 2026-11-07), and this is written down. The literature's long-run prior is positive. "Small" is read as half a typical monthly literature IC. It is not tuned on any backtest (Rule 8.3), and calibration goes to Stage 54.
- **R12 (`universe` required; expiry and staleness).** These are point-in-time and fail-safe guardrails. The brief lists two guardrails; these are added under spec §3.6 and Rule 8.3 (no stale guesses).

## Readings — R1–R18

### R1 Units and return bases
- `View.exp_return` is annualised **by compounding**, `(1+r)^(P/h) − 1` (Stage 04 contract, `core/types/portfolio.py:38-40`). Σ is annualised linearly: `Σ = P × model.cov()`, with `P = quant.features.sessions_per_year` (252).
- Every view is therefore first converted to the **arithmetic annual rate** consistent with Σ: `Q_arith = (P/h)·((1+Q)^(h/P) − 1)`, where `h` is the view's `horizon_days`. This recovers the horizon return exactly and annualises it linearly, so ±r over h gives ±(P/h)·r.
- The pods that build Q linearly (Global Macro: Sharpe × vol; Systematic: Grinold) differ from the contract by less than 2% relative (4.8% → 4.72% at h = 63). The contract's convention is applied to all views alike, and this is noted in the docs.
- μ, π, Q, Σ and Σ_BL are all annual and arithmetic.
- `r_f` = `quant.metrics.risk_free_annual` (0.0 today), the rate the rest of the code uses.
- **What μ means:**
  - In `equilibrium` mode, μ is the expected excess-of-cash return.
  - In `zero_alpha` mode (default), μ is the expected excess return that the views alone imply, on top of a prior of 0 (plus the momentum tilt). Stock-picking views enter as alphas, net of their CAPM premium (R7). The Global Macro pod's excess-return views on ETFs are the only channel for a market or asset-class direction.
  - The docs say this in plain words.

### R2 The maths (He & Litterman 1999), gain form
- Prior μ ~ N(π, τΣ). Views: Pμ = Q + ε, ε ~ N(0, Ω), Ω diagonal. Formulas:
  - `A = PτΣPᵀ + Ω`
  - `G = τΣPᵀA⁺`
  - `μ_BL = π + G(Q − Pπ)`
  - `M = τΣ − GPτΣ`, then symmetrised as `(M + Mᵀ)/2`
  - `Σ_BL = Σ + M`
- **A⁺ is an eigen pseudo-inverse with an absolute cut-off on the prior scale:**
  - `np.linalg.eigh(A)`; eigenvalues ≤ `atol = 1e-12 × λ_max(PτΣPᵀ)` are treated as 0 (a module constant with a docstring, not a config key: it is a numerical tolerance, not a business threshold).
  - It equals the inverse when A is well-conditioned on the prior scale. It gives the Ω → 0 limit when certain views coincide (R4).
  - Unlike a relative cut-off, one near-zero-confidence view cannot erase a certain view (findings 25/32: with `rtol` relative to A, a c = 1 view vanished once another view had c = 1e-12).
  - **No scipy in `src`** (finding 27: untyped, not a declared dependency).
- Generic P (relative views allowed), so the textbook example runs through the same function the fund uses.

### R3 Reference example (Task 3; acceptance "matches the reference example within 1e-6")
He & Litterman (1999), "The Intuition Behind Black-Litterman Model Portfolios". Inputs:
- seven markets (AUS, CAN, FRA, GER, JAP, UK, USA);
- the paper's correlation matrix and volatilities (16.0, 20.3, 24.8, 27.1, 21.0, 20.0, 18.7 %);
- cap weights (1.6, 2.2, 5.2, 5.5, 11.6, 12.4, 61.5 %);
- δ = 2.5 (passed directly; at these inputs σ_mkt = 16.89%, so δ = 2.5 is a Sharpe of 0.422), τ = 0.05;
- view 1: GER vs the rest of Europe (−0.295 FRA, +1 GER, −0.705 UK; Q = 5%);
- view 2: CAN vs USA (+1, −1; Q = 3%);
- Ω = diag(PτΣPᵀ), which is Idzorek's form at c = 0.5 (difference 2.2e-19; noted in the test).

Checks:
- **(a) π pins Σ, w and δ.** The code's π equals the printed π (3.9, 6.9, 8.4, 9.0, 4.3, 6.8, 7.6 %) to ±0.05 pp. The thinnest margin is FRA at 0.042 pp; note it in the worklog.
- **(b) Acceptance check.** μ_BL, M and Σ_BL match an **independent** computation within 1e-6, and the test also asserts ≤ 1e-12. The independent computation is mpmath at 50 digits in the precision (Theil) form `μ = [(τΣ)⁻¹ + PᵀΩ⁻¹P]⁻¹[(τΣ)⁻¹π + PᵀΩ⁻¹Q]`. PyPortfolioOpt's `BlackLittermanModel` is recorded as an external cross-check of the **same gain-form algebra**, not as an independent one.
- **(c) Mandatory: the paper's printed optimal weights**, `w* = (δΣ_BL)⁻¹μ_BL`. These pin the views and M, which (a) and (b) cannot catch: (b) shares P and Q with the code under test, so a typo in P would pass.
  - Expected from the inputs: two views (1.5, 41.9, −3.4, 33.6, 11.0, −8.2, **18.8**) %; view 1 only (1.5, 2.1, −3.9, 35.4, 11.0, −9.5, 58.6) %.
  - The hand-off's quote "USA 29.3" cannot be right: by He & Litterman's identity, w* − w_mkt/(1+τ) = PᵀΛ, view 2 moves CAN and USA by equal and opposite amounts, so CAN 41.9 forces USA 18.8.
  - The executor finds the printed tables in the paper or in a citable reproduction (e.g. Walters, "The Black-Litterman Model in Detail", SSRN 1314585) and records the source and page in the fixture's provenance. The test compares to ±0.05 pp.
  - If no citable printed table can be obtained: stop and ask the orchestrator (do not invent a value).
- **(d) He & Litterman's identities**, which need no source: no views → w* = w_mkt/(1+τ); with views, w* − w_mkt/(1+τ) lies in the row space of Pᵀ (Λ = (0.2976, 0.4176) two views; 0.3168 view 1 only).
- **Stop rule.** If (a) or (c) fails, the inputs are wrong: stop and ask.
- **Fixture.** The values are stored as a fixture with their provenance: script, versions of Python/mpmath/pypfopt/numpy/pandas, exact command, printed values and their max |diff|. The script's docstring says "Task 3" (finding 43).

### R4 Idzorek confidence → Ω
- Closed form (Walters 2011; PyPortfolioOpt): `ω_k = τ·(1 − c_k)/c_k·p_kΣp_kᵀ`, for `c_k ∈ (0, 1]`.
- **For a single view in isolation**, a view at confidence c moves μ_BL and the implied tilt `(δΣ)⁻¹(μ − π)` exactly the fraction c of the way from the prior to the 100% posterior.
- With several views this is not exact. Ω ignores correlation between views; He & Litterman's two views at c = 0.5 move 53.2% and 51.9% of the way. Docs and tests say so; the fraction tests are single-view only and use (δΣ)⁻¹, not Σ_BL (finding 38).
- c = 1 → ω = 0: the posterior satisfies the view exactly. This is brief task 2, tested at the maths level, also with other uncertain views present.
- The maths function refuses c ∉ (0, 1], non-finite c and a non-finite ω (`ValueError`).
- Two coincident 100% views with different Q: the pseudo-inverse gives the limit of both ω → 0 at the same rate, which is their average. τ cancels out of μ_BL under this Ω (it still scales M).

### R5 Trust and the confidence used
- **Effective confidence.** `c_eff = min(max_confidence, t × c)`, where `t` is the pod's trust (finding 2; brief: trust "scales the confidence"; the same form as the pods' own `min(1, conviction × trust)`). The cap makes certainty unreachable from any pod. For a low-trust pod, linear scaling cuts a view's pull in proportion; the odds form would not (t = 0.2: c 0.8 → 0.16 linear vs 0.44 odds).
- **Ω from c_eff.** Ω is computed from `c_eff` by R4's formula. That is finite and positive, because `min_confidence ≤ c_eff ≤ max_confidence < 1` (finding 33's float traps cannot arise).
- **Defaults:** `max_confidence` 0.95, `min_confidence` 1e-6.
- **Drops:**
  - `t × c == 0` → reason `zero_confidence`;
  - `0 < c_eff < min_confidence` → reason `negligible_confidence`.
  - A capped view is listed (`capped`) with its raw and effective c.
- **Trust map.** Keyed by pod id (`PodProposal.pod`). A missing pod gets `portfolio.black_litterman.default_trust` (1.0 until Stage 54).
  - A key that names no configured pod → `ValueError`. An agent-keyed map such as `PodContext.trust` must not silently leave every pod at 1.0 (findings 3/24).
  - A value that is negative or non-finite → `ValueError`.
- **What this trust is.** BL trust is a **pod-level** weight, distinct from the agent trusts already inside the pods' confidences: Fundamental L/S (`research_director`), Global Macro (`global_macro_pm`), Systematic (none). Stage 41 never re-applies those (Backlog 38 → 41).
- **Backlog → 54:** define the pod-level trust so the same forecasts are not scored twice (findings 3/24/41).

### R6 Prior
- **`zero_alpha` (default):** π = the momentum tilt only.
- **`equilibrium`:** π = δΣw_mkt + the tilt.
  - `w_mkt`: market-cap weights of the universe's stocks from **per-listing caps** `caps / classes` (as `_per_listing` in `factor_model.py`; missing classes = 1; findings 20/35: whole-company caps on each listing would double Alphabet's weight). ETFs have no cap weight.
  - Names without a positive finite cap get weight 0 and are listed (`no_cap`). No usable cap at all → `DataError`.
  - Caps come from a `StyleInputs` (point in time, `data_date`; R12).
  - `δ = market_sharpe / σ_mkt`, with `σ_mkt = √(w_mktᵀΣw_mkt)` (annual). The market premium is `δσ_mkt² = market_sharpe × σ_mkt`.
  - The market betas are `β = Σw_mkt / (w_mktᵀΣw_mkt)`. They and the premium are also needed in `zero_alpha` mode when a `total`-basis view is placed (R7).
- **Momentum tilt** (both modes; findings 21/36): `atlas.quant.alpha.calibration.grinold_alpha(z, momentum_ic, σ_spec_ann, horizon=momentum_horizon_days, periods=P)`, reused, not re-derived.
  - `z` is the risk model's `momentum` style exposure (cap-weighted mean 0, equal-weighted sd 1); `σ_spec_ann = √(P·d_i)`; stocks only (ETF exposures are time-series betas).
  - Defaults: `momentum_ic` 0.01, `momentum_horizon_days` 21 (the house IC horizon). A 1σ median-vol name gets about +0.75%/yr.
  - `momentum_ic` 0 turns it off. A model without a `momentum` factor while `momentum_ic ≠ 0` → `ConfigError`.
  - The tilt's cross-sectional mean is not 0. The docs say so, and Task 8 reports its implied market return `w_mktᵀπ_tilt`.
  - The sign and size question is recorded (Collisions above).

### R7 View basis per pod (`PodConfig.view_basis`; findings 1/22/31, B3/16)
A per-pod key, `view_basis: total | excess | sector_relative`, shipped in every pod file. Code default `excess`, the textbook absolute row. Shipped values: `fundamental_ls: total`, `systematic: sector_relative`, `global_macro: excess`, `statarb: excess`, `event_driven: excess` (the last two send no views). Placement of a view on ticker i, from `Q_c` = the clipped arithmetic rate (R9):

| Basis | What the pod's Q is | P row | Q placed |
|---|---|---|---|
| `total` | a total return (thesis p50; Fundamental L/S) | market-hedged: `e_i − β_i·w_mkt` | `Q_c − r_f − β_i·premium` (the alpha over cash and CAPM) |
| `excess` | an excess-of-cash return (trend Sharpe × vol; Global Macro) | `e_i` | `Q_c` |
| `sector_relative` | a Grinold residual vs the equal-weighted sector mean (Systematic) | `e_i − (1/n_s)·Σ_{j∈S(i)} e_j` | `Q_c` |

- **Why the hedged row** (reviewer 3's simulation):
  - `w_mktᵀΣp = 0`, so a stock pick carries no market information. With 20 long/20 short theses, the no-view mean μ was +0.20% with corr(μ, β) −0.02, against +3.58% and 1.000 with plain rows.
  - `p·π_eq = 0` exactly, so in equilibrium mode the view adds alpha on top of the CAPM return.
  - `pΣpᵀ` is the name's residual variance, > 0.
- **`total`-basis views need `market`** (caps) in either mode; without it → `DataError`.
- **Macro channel.** A Global Macro `excess` view on SPY reaches every stock through Σ (β × the view). That is the intended channel for a market view. Its effect on the fund's market exposure is bounded by Stage 42's beta band and Stage 43's hedge, and each pod's own μ (R10) lets Stage 42's per-pod step leave it out.
- **Sector set `S(i)`:** the universe's non-ETF names whose sector dummy is 1 for i's sector, whether or not they have a score. It therefore depends on the `universe` passed (documented; finding 40). The rows sum to 0, and the own weight `1 − 1/n_s` is not a scaling error.
- **Sector columns** are found **by name**: `[f for f in model.factors if f != MARKET and f not in STYLE_NAMES]` (`atlas.quant.risk_model.factor_model`), never by position (finding 28). A stock must have exactly one dummy equal to 1. ETFs are excluded via `model.etfs` first.
- **Drops:** a `sector_relative` view on a name without a sector (an ETF) → `no_sector`; alone in its sector in the universe → `no_sector_peers`.
- **Equilibrium mode and `excess`.** In `equilibrium` mode an `excess` view is read as the full expected excess return. For trend views, whose neutral is 0, this reads a mild bullish trend below the equilibrium premium as bearish. This is documented; `equilibrium` is not the default; Backlog → 54 (calibrate per pod).

### R8 Universe and spillover
- `universe` is a **required** argument: the names that get a μ (finding 6). The production caller passes the day's tradable names; tests and the smoke run pass the model's symbols. The docs say a stale snapshot's delisted names must not be passed.
- Universe names the model does not cover are left out and listed (`uncovered`). A view on a ticker outside the universe is dropped (`not_in_universe`).
- μ is returned for every universe name, including spillover through Σ to names without a view. Which names to trade is Stage 42's job (per-pod names via `views_by_pod`, R15).

### R9 Guardrails
- **Q clip.** `Q_arith` is clipped to ±`max_abs_mu` (0.50) **before** the basis conversion and the maths. A 5-session thesis of +5% would otherwise be about +1,070%/yr and spill everywhere. Each clip is listed per view.
- **Short-horizon shrink** (brief). `s = min(1, horizon_days / short_horizon_days)` (default 5). `Q_eff = p·π + s·(Q_placed − p·π)`: shrunk toward the prior's value of the same portfolio, with confidence unchanged.
  - **It is inert for today's pods** (findings 7/23): the mandate lifts every view horizon to 21 and keeps the annual rate.
  - It is built and tested at the collect/maths level. It does **not** resolve Backlog 38 A4: the Q clip bounds those views. The root cause (the mandate's horizon lift keeps the annual rate, not the horizon return) is re-pointed to Backlog → 55 (pass the pre-mandate horizon, or the `ProposalReport.clips` record, to BL).
- **Output clip.** μ_BL is clipped to ±`max_abs_mu`. Each clipped name is listed and gets a `clip` contribution.
- **Confidence cap** `max_confidence` (R5).

### R10 Source contributions ("which pod drove each μ"; "contributions sum correctly")
- **Decomposition.** μ_BL is linear in the view surprises: `μ_BL − π = Σ_k G[:,k]·(Q_eff,k − p_kπ)`.
- **Sources per symbol:**
  - `prior`: the equilibrium part of π. **Always present**, 0.0 in `zero_alpha` mode (finding 39).
  - `momentum`: the tilt. Present for every symbol when `momentum_ic ≠ 0` (0.0 for ETFs).
  - Each pod: the sum of its views' terms. A zero term is left out.
  - `clip`: `μ_final − μ_BL`, only when clipped.
- **Sum.** The sources add up to μ_final within 1e-9; the contract validates this.
- **Reserved names.** `prior`, `momentum` and `clip` are refused as pod ids, case-insensitively (`ValueError`).
- **A pod's own μ** = `prior + momentum + its entry`. It equals μ minus the other pods' entries and the clip (tested). Stage 42's per-pod step can use it without cross-pod spill (finding 8; Decisions log). **Corrected by D11 ([§ Amendment v2.2](#amendment-v22--task-8-decision-d11-2026-12-17)):** a pod's entry is its share of the joint posterior and includes cross-pod coupling through A⁺. It is not a pod-alone posterior.

### R11 What is not a view
`target_weights` (Stat-Arb, Event-Driven) and `exits` are ignored; the result lists the pods that sent weights. A views-only pod's `max_gross` binds at sizing: Backlog 38 → 41/43 is re-pointed to 42/43.

### R12 Point in time (findings 6/18/14)
Two kinds of date are involved. The BL `as_of` is the **decision day** (`PodProposal.as_of` is the decision day too). `RiskModel.as_of` and `StyleInputs.data_date` are **data dates**: the last close included.
- **Proposals:** `proposal.as_of > as_of` → `LookAheadError`.
- **Model and caps:** `model.as_of >= as_of` → `LookAheadError` (strict: equal would include the decision day's close). Same for `market.data_date >= as_of`.
- **Sessions elapsed** `n` = sessions in `(proposal.as_of, as_of]` (`TradingCalendar(config=cfg.calendar).sessions`, as the pods do).
  - `n ≥ horizon_days` → dropped `expired`;
  - `n > max_proposal_age_sessions` (10: a weekly pod may miss one week) → dropped `stale`.
- **Model age:** sessions in `(model.as_of, as_of]` > `max_model_age_sessions` (30; snapshots are month-end, so ≤ about 23) → `DataError`.
- **ETF exposures** added via `extend_model` keep the snapshot's `as_of`. The docs say they must come from a view at or before the model date.
- Two proposals of one pod in one call → `ValueError`.

### R13 Fail safe (finding 9)
- **No new risk from bad inputs.** A view that cannot be placed is dropped with a reason (`not_in_universe`, `zero_confidence`, `negligible_confidence`, `no_sector`, `no_sector_peers`, `expired`, `stale`), never guessed.
- **No usable view** → μ = π. The result's `prior_only` is True and a **warning** is logged. The docs and the Decisions log say callers (Stages 42/49/55) must treat `prior_only` as "no new risk" (keep the current book): Backlog → 42/55.
- **A pod whose views were all dropped** → warning with the reasons.
- **Empty universe** → empty result.
- **Inconsistent inputs raise:** unknown pod, bad trust, unknown prior, equilibrium or `total` views without caps, look-ahead, old model.
- The risk model's own NaN check is not duplicated: `RiskModel.__post_init__` refuses non-finite x/f/d, so the branch would be unreachable.

### R14 Contract `ExpectedReturns` (findings 26, 39)
In `atlas.core.types.portfolio` as an `AtlasModel`, exported from `atlas.core.types`.
- **Fields:**
  - `as_of: date`;
  - `mu`: `{symbol: Real}`, typed like `SymbolWeights`, reusing `_unique_symbol_keys` so keys that normalise to one symbol are refused;
  - `source_contributions`: `FrozenMap[Symbol, NameMap[Real]]`, with the same duplicate-symbol validator; inner maps are FrozenDicts, so the model is hashable.
- **Validators:**
  - the same symbols in both fields;
  - every symbol has `prior`;
  - each symbol's sources sum to its μ within 1e-9 (a module constant).
- **Tests:** a sample in `tests/unit/core/types/test_types_roundtrip.py` (`test_every_model_has_a_sample`, `test_models_and_maps_are_immutable`) and the types export test.

### R15 Result object `BLResult` (internal frozen dataclass in `black_litterman.py`; finding 8)
- **Contract and prior:** `expected: ExpectedReturns`; `prior: pd.Series` (π including the tilt).
- **Covariances:** `sigma_bl: pd.DataFrame` (annual, exactly symmetric; PSD within −1e-12·trace; finding 42); `cov_mean` (M).
- **Views:**
  - `views` (placed views: pod, ticker, basis, horizon, Q raw/arith/clipped/placed/effective, c raw/effective, trust, horizon factor, β when hedged);
  - `dropped` (pod, ticker, reason); `capped`; `clipped_views`; `clipped_names`;
  - `views_by_pod: Mapping[str, tuple[str, ...]]` (tickers placed per pod);
  - `horizon_days: Mapping[str, float]` (for each directly viewed symbol, the c_eff-weighted mean horizon of its placed views; absent for spillover-only names; for Stage 43's hurdle).
- **Inputs used:** `uncovered`, `no_cap`; `delta`, `premium`, `beta` (Series) when computed; `weight_pods`.
- **Flags and counts:** `prior_only: bool`; `counts` (per pod: placed, dropped by reason, capped).
- Σ_BL stays out of the contract (N×N).

### R16 Backlog 36 → 41 (thesis → view)
The mapping exists since Stage 38 (`view_from_thesis`: annualised p50, confidence = conviction × trust). Stage 41 sets Ω from the confidence by Idzorek's method, as the brief says. Ω from the thesis' p90 − p10 band is not used: re-pointed to Stage 54 with that reason.

### R17 Already-shrunk Q (finding 5)
- Global Macro scales both Q and c by conviction, so its posterior view return is ∝ conviction² (single view, zero prior).
- The Systematic Q is a Grinold-refined forecast, with c from the IC t-stat.
- The Fundamental Q is the raw p50.
- Stage 41 takes each pod's Q and c as given: the BL layer does not second-guess a pod's calibration. Recorded with these numbers. Task 8 reports each pod's share of Σ|μ − π| so any imbalance is visible. Backlog → 54 (per-pod calibration).

### R18 Correlated views (findings 13, 38)
- Ω is diagonal, so a pod's many views from one model count as independent evidence. Thirteen bullish equity-ETF views at c 0.5 act like a market view at c ≈ 0.93.
- Documented in `docs/black-litterman.md`. Task 8 reports the macro views' implied market move `w_mktᵀ(macro contribution)`. Backlog → 54 (per-pod error correlation in Ω).

## Decisions — D1–D9
- **D1 Config.**
  - `BlackLittermanConfig` at `portfolio.black_litterman` (`atlas.core.config`), shipped in `config/fund.yaml` under `portfolio:` with a comment per key. Code defaults mirror the YAML:
    - `prior: zero_alpha` (`zero_alpha | equilibrium`)
    - `market_sharpe: 0.4` ((0, 2])
    - `momentum_ic: 0.01` ([−0.1, 0.1])
    - `momentum_horizon_days: 21` (int [1, 252])
    - `tau: 0.05` ((0, 1])
    - `max_abs_mu: 0.50` ((0, 5])
    - `short_horizon_days: 5` (int [1, 252])
    - `default_trust: 1.0` ([0, 10])
    - `max_confidence: 0.95` ((0, 1])
    - `min_confidence: 1e-6` ((0, 0.5))
    - `max_proposal_age_sessions: 10` (int [1, 252])
    - `max_model_age_sessions: 30` (int [1, 252])
  - Model validator: `min_confidence < max_confidence`. Ints refuse bools.
  - **No cross-validator on pod names** (B3).
  - `PodConfig.view_basis` (R7): `Literal["total", "excess", "sector_relative"] = "excess"`. Set in `_default_pods()` and written, with a comment, in all five `config/pods/*.yaml`.
- **D2 `atlas.portfolio.views`:** `ViewBasis` (StrEnum), `PlacedView` and `DroppedView` (frozen), `ViewSet` (`rows`, `dropped`, `capped`, `weight_pods`), and these helpers:
  - `arithmetic_annual(q, horizon_days, *, sessions_per_year)`;
  - `effective_confidence(c, trust, *, max_confidence)`;
  - `horizon_factor(h, short)`;
  - `collect_views(proposals, *, as_of, pods, trust=None, config, calendar) -> ViewSet`. It runs the R12 time checks, R5 trust, R1 conversion, R9 clip and shrink factor, and R4/R5 drops, and flattens in a stable order: pods sorted by name, views in proposal order. Basis placement that needs Σ and β happens in `black_litterman.py`.
- **D3 `atlas.portfolio.black_litterman`** (numpy/pandas only; mypy-clean):
  - **Maths:**
    - `bl_posterior(prior, sigma, p, q, omega, *, tau) -> Posterior(mu, cov_mean, gain)` (R2: eigen pseudo-inverse, symmetrised M);
    - `idzorek_omega(p, sigma, confidence, *, tau)`;
    - `risk_aversion(sigma, w_mkt, sharpe)`, `equilibrium_prior(sigma, w_mkt, delta)`, `market_betas(sigma, w_mkt)`;
    - `market_weights(market, symbols, etfs)` (per listing);
    - `momentum_tilt(model, symbols, ic, *, horizon, periods)`.
  - **Assembly:** `sectors_of(model, symbols)`, `pick_matrix(rows, universe, sectors, beta, w_mkt)` (R7).
  - **Entry point:** `expected_returns(proposals, model, *, as_of, universe, market=None, trust=None, config=None, calendar=None) -> BLResult`. `config` is an `AtlasConfig` (default `load_config()`), for the pods' `view_basis`, `portfolio.black_litterman`, `quant.metrics.risk_free_annual` and `quant.features.sessions_per_year`. `calendar` defaults to `TradingCalendar(config=cfg.calendar)`.
- **D4 Contract** `ExpectedReturns` (R14).
- **D5 Docs.** A new `docs/black-litterman.md`: what the stage does; the formulas; each reading in plain words (units and bases, what μ means per mode, the hedged rows, the macro channel, the confidence cap, trust, spillover, correlated views, the inert shrink, the guardrails); how to call it; what is left to later stages. In `docs/pods.md`, only the "Left to later stages" lines that Stage 41 settles point to it.
- **D6 Logging.** structlog `get_logger(__name__)`, one summary line per call (views placed, dropped by reason, capped, clipped; prior mode; δ; timings), with the bound `run_id`. Warnings on `prior_only` and on a pod with all views dropped. No new audit event (the fund-day record of μ is Stage 55's: Backlog).
- **D7 Determinism.** The same inputs give a bit-identical output: stable order, no randomness. Property tests use hypothesis with `@settings(derandomize=True, deadline=None, max_examples=…)` and bounded strategies (confidence ≥ 1e-4, `allow_subnormal=False`). Explicit regression tests cover the tiny and degenerate cases (finding 25).
- **D8 Scope kept out:**
  - the optimiser and its Σ choice (42);
  - sizing, hedging, a views pod's `max_gross` and the cost hurdle (42/43);
  - computing trust (54);
  - the audit record of the day's μ (55);
  - Ω from the thesis band (54);
  - correlated-view Ω (54).
- **D9 Commits.** One commit per task, `stage-41 (part 2): task N — <what>`, each after that task's tests pass, with the Rule 6A checks. Push the branch after each commit. CI is checked on the latest pushed commit at Task 9. Superseded (cancelled) runs are not failures; a completed red run is fixed first.

## Amendment v2.1 — Task 8 decision D10 (2026-12-17)
Written by the orchestrator, part 3 ("Continue Stage 41 (part 3) — orchestrator", `local_2f4b12f0-9342-4941-9017-365aca025ba3`), in answer to the executor's Task 8 stop.

**What run 1 showed** (`a747ef7`; kept in the records as run 1, unedited):
- T3 passed on all four runs. T1 and T2 passed on 2020-03-23.
- On 2021-06-07, T1 failed: the no-view mean of the `fundamental_ls` contribution was +1.99% (limit 0.5%; its β correlation, −0.11, passed). T2 failed too: +2.92% in `zero_alpha` and +2.52% in `equilibrium` (limit 1%).
- Diagnosis (`artifacts/smoke/diag.txt`, `zero_alpha`, one pod at a time):
  - the hedged `total` rows alone give w′Δμ = 0 exactly;
  - the `sector_relative` rows alone give w′Δμ = −2.28% (2021) and −2.02% (2020);
  - the Global Macro views alone give +2.10% and −9.64%;
  - all pods together give +5.03% and −8.84%.

**D10 (a): `sector_relative` rows are market-hedged too (R7 amended).**
- **Why.** R7's own reason, that a stock pick carries no market information, holds for the Systematic pod's residual forecasts as much as for the Fundamental alphas.
  - The plain sector-relative row has w′Σp = σ²_m·(β_i − β̄_S), where β̄_S is the sector's equal-weighted mean beta. This is not 0 whenever a name's beta differs from that mean.
  - So a set of residual forecasts implied a market move of about −2% that no pod proposed (spec §3.6, §9 beta band).
  - In `equilibrium` mode it also gave p·π_eq ≠ 0, so the residual forecast fought the CAPM spread between the name and its sector.
- **New row.** `s_i = e_i − (1/n_s)·Σ_{j∈S(i)} e_j` as before, then `p = s_i − b_i·w_mkt` with `b_i = s_iᵀΣw_mkt / (w_mktᵀΣw_mkt) = β_i − mean_{j∈S(i)} β_j`.
  - Q placed is unchanged (`Q_c`).
  - Hence w′Σp = 0 and p·π_eq = 0 exactly. The sector part `s_i` still sums to 0; the full row sums to −b_i.
- **Caps needed.** `sector_relative` views now need `market` (caps) in either mode, as `total` views do: without it → `DataError`. The `no_sector` and `no_sector_peers` drops still come first, unchanged.
- **`excess` stays the plain row.** The Global Macro pod's ETF views remain the intended market channel (R7, "Macro channel").
- **Tests, written first** (in `test_black_litterman.py`):
  - for a `sector_relative` row, |w′Σp| ≤ 1e-12·(w′Σw), and the sector part sums to 0 (≤ 1e-12);
  - p·π_eq = 0 in `equilibrium` mode;
  - a view set of `sector_relative` views only, whose shorts are high-beta, gives |w′(μ − π)| ≤ 1e-12. The same set on the unhedged row (built in the test) gives a clearly non-zero move;
  - `sector_relative` views without `market` → `DataError`;
  - the existing `sector_relative` tests are updated to the new row, and no assertion is weakened.
- **Docs.** Update `docs/black-litterman.md` (the R7 table and the reason for hedged rows), the module docstrings, and any field doc that says β is only for `total` views.

**T3 restated for the new row.** "The sector-relative rows sum to 0 (≤ 1e-12)" becomes: the sector part `s_i` of each `sector_relative` row sums to 0 (≤ 1e-12), and every `total` and `sector_relative` row has |w′Σp| ≤ 1e-12·(w′Σw). It guards the same thing as before (a purely relative view inside the sector), on the row as now defined.

**Run 2 and how it is judged. Fixed now, before run 2.**
1. Re-run `smoke_run.py` on the fixed code with the same days, the same synthetic set and the same T1–T3 thresholds. Report run 2 next to run 1.
2. Added checks, pre-registered now (before run 2) and labelled "added after run 1 (D10)":
   - **S1** (exact): the stock pods only (`fundamental_ls` + `systematic`, no macro), and each of them alone: |w′(μ − π)| ≤ 1e-10. Both days, both modes.
   - **S2**: `fundamental_ls` only: |corr(μ − π, β)| over the no-view stocks ≤ 0.3.
   - **S3** (report only):
     - the market move w′(μ − π) with macro alone, with all pods, and the difference;
     - for `fundamental_ls` alone, the equal-weighted and cap-weighted no-view means, and the zero-sum identity `Σ_viewed w·Δμ = −Σ_no-view w·Δμ`.
3. Judgement:
   - **T1's mean bound.**
     - With hedged rows, the cap-weighted alphas over the whole market sum to 0. A long-biased view set covering 39% of the cap therefore forces the no-view names to lag: −1.83% equal-weighted for `fundamental_ls` alone in run 1.
     - The bound came from the reviewers' balanced 40-name simulation. The plan's own synthetic set cannot reach it. That is a plan error (the orchestrator's), not a code defect.
     - Rule: if in run 2 **only** T1's mean fails, with T1's β correlation, T2, T3, S1 and S2 all passing on every run, then T1 is recorded as **FAILED as pre-registered**, with this reason and a Decisions-log row. No threshold is edited, and the failure does not block.
   - **Any other failure in run 2** (T2, T3, S1, S2, or T1's correlation): **stop and report to the orchestrator** with S3 before going on.
   - Otherwise, commit Task 8 and go on to Task 9.

**Executor deviations, accepted:**
- **Task 3:** with no views, M = τΣ (handoff-2 Addendum).
- **Task 5:** `collect_views(..., sessions_per_year=)` and `ViewSet.exit_pods` were added. The red step was not run separately; Task 9's mutation testing is the check on test strength.
- **Task 6:** the unit-level basis test asserts w′Δμ = 0 (≤ 1e-12) for hedged rows against +11–14% for plain rows, plus a ±0.5% mean on a 7-view set (22% of the cap), instead of |corr| ≤ 0.3 on 12 names. The exact identity is the structural property; the β correlation is checked on the real lake (T1, S2).
- **`_per_listing`** is imported from `factor_model` (a private name). This reuses the risk model's own per-listing rule (R6) instead of deriving it again.

**Decisions-log row (the executor adds it):** `| 2026-12-17 | 41 | D10: sector_relative view rows are market-hedged (p = e_i − sector mean − (β_i − β̄_S)·w_mkt); T3 restated for the new row; S1–S3 pre-registered before smoke run 2; T1's no-view mean bound recorded as a plan error (it cannot be reached for a long-biased set on 39% of the cap under hedged rows), so if only it fails it is recorded FAILED and does not block | Smoke run 1 (2021-06-07): Systematic sector-relative rows alone implied a −2.3% market move (w′Σp = σ²(β_i − β̄_S) ≠ 0), against R7's own reason and spec §3.6/§9; total rows alone gave w′Δμ = 0 exactly ([plan § Amendment v2.1](stages/stage-41-black-litterman/plan.md)) |`

## Amendment v2.2 — Task 8 decision D11 (2026-12-17)
Written by the orchestrator, part 3, in answer to executor 3a's stop after run 2 (`87ece96`).

**What run 2 showed** (D10 in place; run 1 kept in `artifacts/smoke/run1/`):
- **T3 passes** on all four runs. **S1 passes exactly**: about 1e-17 for the stock pods together and for each alone, on both days and in both modes. Without the Global Macro rows, the stock pods carry no market information at all.
- **T1's mean fails** on 2021-06-07: +1.87% in the all-pods run. For `fundamental_ls` alone, the no-view mean is −2.12% equal-weighted and −0.30% cap-weighted, and the zero-sum identity holds (+0.18% / −0.18%).
- **T2 fails** on 2021-06-07: +3.55% in both modes. Market move: macro alone +2.10% (zero_alpha) / −4.03% (equilibrium); all pods +5.79% / −0.49%; difference +3.69% / +3.54%. On 2020-03-23, T2 passes (+0.56%).
- **S2 fails** on 2020-03-23: corr +0.445 (limit 0.3). The spillover is small there: no-view mean −0.26% equal-weighted, +0.05% cap-weighted. On 2021-06-07, S2 passes (−0.219).

**D11: the three failures are recorded as FAILED as pre-registered and accepted, with their mechanism. No threshold is edited.**
- **T1 mean.** This is the zero-sum identity of hedged alphas, as decided in v2.1.
- **T2: the stock pods' views reconciled with the macro pod's absolute ETF views.**
  - The stock rows have w′Σp = 0, so w′Δμ = τ·Σ_{j∈macro} (w′Σp_j)·(A⁺s)_j: only the macro rows carry the market.
  - With macro rows present, the stock pods' share of the market move is τ·Σ_{j∈macro}(w′Σp_j)·Σ_{k∈stock}(A⁺)_{jk}s_k. It depends on the macro rows being there, not on the macro pod's Q. That is why T2 is identical in both prior modes.
  - Example: "energy names will lag the market" (relative) together with "XLE returns x" (absolute) implies something about the market. BL is meant to blend views this way (brief: "BL blends them"; R8).
  - The design intent holds exactly: without the macro pod there is no market move (S1).
- **S2: spillover through sector and style covariances.** On 2020-03-23 this spillover happens to correlate with β, but it is not a market bet: w′Δμ = 0 exactly, and the means are a fraction of a percent. Hedged rows guarantee w′Σp = 0, not zero correlation across names. The 0.3 bound had no structural basis (the orchestrator's pre-registration error).
- **Why these checks failed.** They were written expecting hedged rows to remove every β-related and market effect, even in the joint run. That expectation was wrong; it is a plan error, not a code defect. The property they were meant to protect (no market bet from stock picks) is proven exactly by S1, and on the unit level by the Task 6 and D10 tests.
- **Correction to R10.** A pod's entry in `source_contributions` is its share of the **joint** posterior. With views from several pods, it includes coupling terms through A⁺, so it is **not** a pod-alone posterior. Stage 42 cannot use it "without cross-pod spill", as R10 claimed. On 2021-06-07 the stock pods' entries carried a +3.55% market component that exists only together with the macro rows.

**What the executor does (test-first where code or docs tests change):**
1. In `docs/black-litterman.md`, add a section **"Cross-pod coupling"**: T2's mechanism in plain words, with the 2021-06-07 numbers and the energy/XLE example. In the same place, briefly explain T1's zero-sum offset and S2's factor spillover.
   - Correct every place that says a pod's own μ has no cross-pod spill: R10's line in the docs, the `BLResult` and contribution docstrings, and `docs/pods.md` if it says so.
   - Extend `test_the_black_litterman_page_explains_the_stage` so it requires the new heading. Run it red first.
2. Task 8 records:
   - in the worklog and the Task 8 section of `verification.md`, list T1 mean, T2 and S2 as **FAILED as pre-registered**, each with its numbers and D11's reason;
   - keep run 1 and run 2;
   - set the smoke summary's `judgement` to "accepted by orchestrator decision D11".
3. Backlog:
   - **→ 42:** the joint μ can carry a market component from cross-pod coupling (2021-06-07: +3.7 pp beyond the macro views alone, from market-neutral stock views). Stage 42 bounds it with the beta band and decides whether per-pod sizing uses the joint entries or pod-alone posteriors.
   - **→ 54:** whether the coupling of absolute ETF views and relative stock views should be damped, for example through view-error correlation, together with the R18 item.
4. Add the Decisions-log row below. Commit `stage-41 (part 3): task 8 — real-lake smoke run (D11)` and push. Then update `handoffs/executor-handoff-3.md`: Task 8 done; next is Task 9.

**Decisions-log row:** `| 2026-12-17 | 41 | D11: smoke run 2 — T1's no-view mean (2021), T2 (2021, +3.55%) and S2 (2020, corr 0.445) recorded FAILED as pre-registered and accepted; no threshold edited; R10 corrected (a pod's contribution is its share of the joint posterior, including cross-pod coupling, not a pod-alone posterior); Backlog → 42 (market component from coupling; per-pod sizing) and → 54 | S1 shows the stock pods' rows carry exactly no market information (about 1e-17) without the macro rows; T2's move exists only through BL's intended blending of relative stock views with the Global Macro pod's absolute ETF views (it does not depend on the macro Q); S2 is sector/style spillover with w′Δμ = 0 and means under 0.3%; the checks expected hedged rows to remove all β and market effects in the joint run, an orchestrator plan error ([plan § Amendment v2.2](stages/stage-41-black-litterman/plan.md)) |`

(Correction, v2.3: S1 is at most 1.0e-16, not "about 1e-17". It is about 1e-17 on 2021-06-07 and up to 1.0e-16 on 2020-03-23, per audit finding 4. Every other number stands.)

## Amendment v2.3 — audit findings and R3(c), decision D12 (2026-12-17)
Written by the orchestrator, part 4 ("Continue Stage 41 (part 4) — orchestrator", `local_de8caace-f4f7-44cf-86e2-cd682c6e4ea1`), after the audit by "Stage 41 auditor" (`local_0abf7b16-66a4-467b-b3fd-2770a8de5c15`) on `343883a`.

**Audit result.** PASS for everything except R3(c). All four re-runs were green, and the smoke re-run reproduced run 2 exactly. The auditor judged D10 and D11 sound. There are five minor findings and no blocker or important one.

**D12 (a): the five findings are all fixed in Task 10.**
1. **`plan.md` boxes.** The executor ticks Tasks 0b–9 and their sub-boxes, on the orchestrator's word, each with a pointer to its worklog entry. Task 8 carries the note "done by D11".
2. **The `ExpectedReturns` docstring** (`core/types/portfolio.py`) still reads as a pod-alone share. Fix it test-first:
   - a docstring test that requires the entry to be described as the pod's share of the *joint* posterior, cross-pod coupling included; red first;
   - then the docstring change;
   - rename `test_a_pods_own_mu_equals_mu_minus_the_other_pods_and_the_clip` so that its name says it checks the sum identity (for example `test_a_pods_entry_is_mu_minus_the_other_sources_and_the_clip`). The assertion does not change.
   - R10's line in this plan stays as written: Amendment v2.2 corrects it.
3. **`_per_listing`.** Accepted for Stage 41: it reuses the risk model's own per-listing rule, and a test pins the behaviour. A Backlog item covers the rest: in any stage that touches `factor_model`, make it public or re-export it, and add a test in `tests/unit/quant/risk_model/` that BL's market weights and the risk model agree. Expected impact: low (a rename would break the import).
4. **S1 wording.** Replace "about 1e-17" with "at most 1e-16" (about 1e-17 on 2021-06-07, up to 1.0e-16 on 2020-03-23) in:
   - `verification.md` (Task 8 block);
   - `docs/black-litterman.md`;
   - the `PROGRESS.md` Backlog line (Stage 41 D11 → 42) and the D11 Decisions-log row;
   - each with a note "(corrected 2026-12-17, audit finding 4)".
   - The worklog's past entries stay as written. The new worklog entry records the correction.
5. **Named tolerances.** `abs_tol=1e-9` in `sectors_of` becomes a module constant `SECTOR_DUMMY_ATOL`, and the contract's `_SUM_TOLERANCE` gets the same one-line docstring form as `PSEUDO_INVERSE_RTOL`: what it bounds, and its unit. Behaviour does not change; the full suite proves it.

**D12 (b): R3(c), what the paper prints and the external check.**
- **Finding (orchestrator part 4, read-only).** The Goldman Sachs edition of He & Litterman (December 1999) prints no number for w\*, μ_BL or λ.
  - Public copy: https://www.cis.upenn.edu/~mkearns/finread/intuition.pdf. Its text was extracted completely: all streams inflated, and none failed.
  - Its only numeric tables are Table 1 (volatilities, cap weights, equilibrium π; Appendix A, p. 16) and Table 2 (correlations, p. 15).
  - The optimal weights appear only as bar charts with axis ticks and no data labels: Charts 2B and 2C (one view, pp. 7–8), 3A and 3B (two views, p. 9), and 5–7. Each is marked "This chart is to be used for illustrative purposes only".
  - So R3(c)'s premise, "the paper's printed optimal weights", was a plan error (the orchestrator's; review finding 37). This edition prints none.
  - A later edition (SSRN 334304) may print numeric tables. It is not reachable (403), and its contents are not confirmed.
- **A citable reproduction exists for view 1** (R3(c) allows "a citable reproduction"). MathWorks documentation, MATLAB Coder example "Generate Code to Optimize Portfolio by Using Black Litterman Approach" (release R2026b): https://www.mathworks.com/help/coder/ug/portfolio-optimization.html.
  - Its `hlblacklitterman.m` cites He & Litterman (1999). It prints a "View 1" table with P (−29.5 FRA, 100 GER, −70.5 UK), μ and w\* per country, and λ 0.317 and ω/τ 0.0213.
  - Those values agree with this stage's fixture to every digit shown (`w_star_one_view`, `mu_bl_one_view`; λ_HL = (1+τ)·Λ = 0.3168).
  - It is MathWorks' computation from the paper's inputs, not the paper's print, and it has no two-view table.
- **So R3(c) is met for view 1 by a citable reproduction (once Task 10 adds the test). It is not met for the two-view w\*: no printed or citable two-view table was found.**
  - The two-view case keeps its substitutes: P and Q from the paper's text, mpmath and PyPortfolioOpt to 1e-12, the computed-w\* regression test, and He & Litterman's identity (Λ to 3.6e-16, per the auditor's own check).
  - The two-view part needs the owner, under Rule 1.4: a waiver, or a numeric table from a later edition. DONE waits for that answer.
- **Owner's answer (2026-12-17):** "Waive the check" (chat "Stage 41", verbatim). R3(c) is waived under Rule 1.4; the MathWorks view-1 test replaces it. DONE no longer waits on R3(c).

### Task 10 — Audit fixes and the R3(c) external check (executor)
- [x] **Audit records first.** Commit the auditor's `verification.md` Audit block and `artifacts/audit/` as they are: `stage-41 (part 4): audit records`. In the same commit, fill handoff-3's "Continued by:" line with "Continue Stage 41 (part 4) — orchestrator, `local_de8caace-f4f7-44cf-86e2-cd682c6e4ea1`". Commit this amendment too.
- [x] **R3(c) view-1 external check, test-first.**
  - Fetch the MathWorks page yourself (read only) and copy its View 1 table as displayed.
  - Store it in a new hand-entered fixture `tests/unit/portfolio/fixtures/mathworks_he_litterman_view1.json`, with its provenance: URL, title, product, release, access date, the values as displayed, and a note that this is a third-party computation from the paper's inputs, not the paper's print.
  - Write `test_view_one_matches_the_published_mathworks_reproduction`. It runs the project's own BL on the He & Litterman inputs with view 1 only and compares, each to half a unit in the last digit shown:
    - μ_BL per country;
    - w\* per country;
    - λ_HL = (1+τ)·Λ;
    - ω/τ = pΣpᵀ.
  - Run it red first: for example, compare against a deliberately wrong copy, or before the fixture exists. Record the red run.
  - If any value disagrees: stop and ask the orchestrator. Do not adjust a tolerance or a value.
- [x] **Fix the provenance text of the generated fixture.** `he_litterman_1999.json` → `printed_w_star` must say what D12 found: the 1999 paper prints w\* only as charts (with the public copy's URL and the chart and page numbers); view 1 is checked against the MathWorks reproduction (test name). Change the text in `artifacts/reference/he_litterman_reference.py` and regenerate the fixture with the command recorded in it. The diff must show only that field (and versions or platform strings, if they changed). If any number changes, stop and ask.
- [x] Findings 1–5 as in D12 (a). Finding 2 is test-first.
- [x] **Records.**
  - `verification.md`:
    - Known gaps, R3(c): view 1 met (test name, source); two-view part open and owner-pending, with D12's finding;
    - the acceptance list gets the new test;
    - the Verification evidence block is refreshed from the re-runs below.
  - `worklog.md`: a Task 10 entry with role and route, red and green runs, and the files changed.
  - `PROGRESS.md`:
    - a D12 row in the Decisions log;
    - the `_per_listing` Backlog item;
    - the handoff-note draft updated (audit PASS except R3(c); status stays `IN PROGRESS`).
- [x] **Verification on the final code.** Run these one after another, never two full suites at once, and save the raw output to `artifacts/`:
  - the brief's Verify;
  - `uv run pytest -q`;
  - `make check`;
  - `make test-integration`.
- [x] **Git.** Commit `stage-41 (part 4): task 10 — audit fixes, R3(c) view-1 external check` (Rule 6A checks). Push, check `git status -sb`, and check CI on the full SHA. Then report to the orchestrator.

**After Task 10:**
- The auditor re-audits the changed parts and re-runs the full verification itself (Rule 9.5.4 and 9.5.5), then updates its Audit block.
- With PASS and the owner's R3(c) answer recorded (waiver or table), the orchestrator decides DONE, and the steps of § "After Task 9" follow.

**Decisions-log row (the executor adds it):** `| 2026-12-17 | 41 | D12: audit PASS except R3(c); five minor findings fixed in Task 10 (plan boxes, ExpectedReturns docstring "joint", _per_listing → Backlog, S1 "≤ 1e-16", named tolerances); R3(c): He & Litterman (1999) prints no w*/μ/λ numbers (charts only: Charts 2B–3B, pp. 7–9; tables only π and correlations), so R3(c)'s "printed table" premise was a plan error; view 1 is checked against the published MathWorks reproduction (MATLAB Coder example, R2026b) to every digit shown; the two-view w* has no printed or citable source and needs the owner (Rule 1.4) | Read-only extraction of the full 1999 paper (public copy, cis.upenn.edu); MathWorks "View 1" table agrees with the fixture to all digits shown; the auditor's own check of the identity w* − w_mkt/(1+τ) = PᵀΛ to 3.6e-16 ([plan § Amendment v2.3](stages/stage-41-black-litterman/plan.md)) |`

## Tasks
Execute in order. Tick a task only after its tests have run and passed in this part. Every worklog entry names the role and the chat.

### Task 0b — Records for part 2 (executor)
- [x] Rule 0 and Rule 9.2.4: `get_session` "self" shows `claude-sonnet-5-5` / `medium`; state the role line.
- [x] Gate artifact (a), in this order:
  1. Copy the current working-tree `artifacts/gate-pytest-43612e5.txt` (the first launch, 908.85 s) to `artifacts/gate-pytest-43612e5-run1-overlap.txt`.
  2. `git restore` the committed `gate-pytest-43612e5.txt` (906.31 s).
  3. Worklog entry correcting the part-1 entry: the first launch was not killed; it finished green and overwrote the file after `4426af6`. The two runs overlapped. Record the orchestrator's decision (gate stands, no solo re-run, reason as in this plan's Gate check) and the finding-12 deviation.
- [x] (b) CI on `4426af6`: look the run up by its full SHA and record the result. If red, report to the orchestrator before going on.
- [x] (c) `handoffs/handoff-1.md` "Continued by:" → `Continue Stage 41 (part 2) — orchestrator` (`local_5dd0ee08-5503-4f29-8a84-39a65f5ae9d7`), 2026-12-16.
- [x] `PROGRESS.md › Decisions log`: add the rows in [§ Decisions-log rows](#decisions-log-rows-for-task-0b).
- [x] Commit `stage-41 (part 2): plan v2, part-2 records` (Rule 6A: staged diff = `plan.md`, worklog, handoff-1, the two gate artifacts, PROGRESS); push; `git status -sb` level with origin.

### Task 1 — Config (`BlackLittermanConfig`, `PodConfig.view_basis`) — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 1"
- Files: `src/atlas/core/config.py`, `config/fund.yaml`, `config/pods/*.yaml`. Tests: `tests/unit/portfolio/test_black_litterman_config.py`; `tests/unit/core/test_config.py` must stay green (in particular `test_pod_files_define_the_pod_set`, `test_fund_yaml_matches_the_defaults`, `test_every_config_key_is_written_in_yaml`, `test_every_yaml_key_has_a_comment`).
- [x] Failing tests:
  - the shipped files load; code defaults equal the YAML;
  - each bound is refused: bools; τ 0 or > 1; `max_abs_mu` 0; `short_horizon_days` 0; `momentum_ic` beyond ±0.1; negative `default_trust`; `min_confidence ≥ max_confidence`; an unknown prior; an unknown `view_basis`;
  - the shipped pods' bases are as in R7;
  - a two-pod config dir without `systematic` still loads (B3);
  - env override works (`ATLAS__PORTFOLIO__BLACK_LITTERMAN__TAU`).
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 2 — Contract `ExpectedReturns` — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 2"
- Files: `src/atlas/core/types/portfolio.py`, `src/atlas/core/types/__init__.py`. Tests: the portfolio-contract test file under `tests/unit/core/types/` (find it), `test_types_roundtrip.py` (one exact sample) and the types export test.
- [x] Failing tests:
  - a valid instance;
  - sums off by more than 1e-9 refused; within tolerance accepted;
  - symbol sets that differ refused; missing `prior` refused;
  - NaN or inf refused;
  - keys normalised; duplicates after normalisation refused, in `mu` and in the outer contributions map;
  - hashable; inner maps immutable;
  - JSON round trip.
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 3 — BL maths and the He & Litterman reference (brief task 1) — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 3"
- Files: create `src/atlas/portfolio/black_litterman.py` (maths part). Tests: `tests/unit/portfolio/test_black_litterman.py`. Reference: `artifacts/reference/` (script, JSON, run log).
- [x] Review, fix and run the reference script (R3, finding 43).
  - Command: `uv run --no-project --python 3.12 --with mpmath==1.3.0 --with pyportfolioopt==<pin> …`, with `allowed_domains` pypi.org and files.pythonhosted.org.
  - mpmath and PyPortfolioOpt must agree to ≤ 1e-10.
  - The JSON carries the versions, the command, π vs printed, w* vs printed (R3c source and page) and Λ.
  - Copy the values into `tests/unit/portfolio/fixtures/he_litterman_1999.json`, or a module constant with the provenance in its docstring.
- [x] Failing tests:
  - (a) π vs printed to ±0.05 pp;
  - (b) μ_BL, M and Σ_BL vs mpmath within 1e-6, also asserting ≤ 1e-12;
  - (c) printed w* to ±0.05 pp, both cases;
  - (d) the two identities;
  - `risk_aversion` gives the Sharpe asked for;
  - gain form = precision form on random well-conditioned problems (hypothesis, D7);
  - no views → posterior = prior and M = 0;
  - M and Σ_BL exactly symmetric and PSD within −1e-12·trace;
  - **a c = 1 view plus a c = 1e-13 view: the certain view is still met exactly** (R2 cut-off);
  - shape and finite-input checks raise `ValueError`.
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 4 — Idzorek confidence mapping (brief task 2) — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 4"
- Files: `black_litterman.py`, `test_black_litterman.py`.
- [x] Failing tests:
  - `idzorek_omega` closed form; He & Litterman's Ω equals it at c = 0.5;
  - **100% confidence → the posterior equals the view** (absolute view and relative view, also with other uncertain views present);
  - c → the posterior moves exactly c of the way, **single view only** (several c values; μ and `(δΣ)⁻¹(μ − π)`);
  - c ∉ (0, 1], NaN, and a c so small that ω overflows → `ValueError`;
  - τ cancels out of μ_BL;
  - two coincident 100% views → their average;
  - a 2-name sector with both names viewed at c = 1 and Q_A ≠ −Q_B → finite μ, and the decomposition still sums.
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 5 — View collection (`views.py`) — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 5"
- Files: create `src/atlas/portfolio/views.py`. Tests: `tests/unit/portfolio/test_views.py`.
- [x] Failing tests:
  - flattening order;
  - `arithmetic_annual`: ±r over h gives ±(P/h)·r; h = P is the identity; +5%/21 → 0.60;
  - `effective_confidence`:
    - linear in t below the cap; capped at `max_confidence` and listed;
    - c = 1 with t = 0.2 → 0.2; c = 1 with t = 1 → 0.95;
    - t = 0 → `zero_confidence`; c = 1 with t = 0 → dropped, not 0/0;
    - subnormal c → `negligible_confidence`;
  - bad trust: negative, NaN, or a key naming no configured pod → `ValueError`; a missing pod → `default_trust`;
  - `horizon_factor`: 1 → 0.2, 4 → 0.8, 5 and 21 → 1;
  - Q clip at ±`max_abs_mu`, listed;
  - basis per pod from `PodConfig`;
  - `target_weights` and `exits` ignored and listed;
  - time checks:
    - future proposal → `LookAheadError`;
    - `expired` when the sessions elapsed reach the horizon;
    - `stale` beyond `max_proposal_age_sessions`;
    - an older proposal within both limits is accepted;
  - pod checks: duplicate pod → `ValueError`; unconfigured pod → `ValueError`; reserved pod names (`prior`, `Momentum`, `CLIP`) → `ValueError`.
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 6 — `expected_returns` end to end (brief tasks 3 and 4) — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 6"
- Files: `black_litterman.py`, `test_black_litterman.py` (the acceptance tests live here, so the brief's Verify covers them).
- Fixture: a small synthetic `RiskModel` built with the **real factor names** (market, several real GICS sector names, `momentum` and at least one other style), one ETF in `etfs`, and a matching `StyleInputs`, including one two-listing company.
- [x] Failing tests:
  - **Priors.**
    - Zero-alpha: the tilt equals `grinold_alpha` with horizon 21 (magnitude pinned); ETFs get no tilt; `momentum_ic` 0 → π = 0; no momentum factor with ic ≠ 0 → `ConfigError`.
    - Equilibrium: π = δΣw; δ from the Sharpe; ETF π from covariance.
    - Per-listing caps: the two-listing company's combined weight equals its single cap share.
    - Missing caps → `DataError`; bad caps listed (`no_cap`).
  - **Basis placement (R7).**
    - `total`: hedged row with `w_mktᵀΣp = 0` and `p·π_eq = 0`; Q placed = `Q_c − r_f − β·premium`. **A long-biased set of `total` views under `zero_alpha` gives names without views a mean μ within ±0.5% with |corr(μ, β)| ≤ 0.3, and the implied market return `w_mktᵀ(μ − π)` within ±0.5%. The same set with basis `excess` shows the spillover the hedged rows prevent** (test pinned on the fixture). `total` views without `market` → `DataError`.
    - `excess`: plain row.
    - `sector_relative`: rows sum to 0, equal-weighted sector mean with the own name included; `no_sector` and `no_sector_peers` drops.
  - **Conflicting views on one ticker from two pods** are kept as two rows and blended: equal confidence → between the two; higher confidence pulls closer; the precision-weighted limit checked numerically (brief task 3).
  - **Trust scaling and contributions** (brief task 4):
    - trust 2 vs 1 moves μ toward that pod's view;
    - trust 0 removes it;
    - the Director's and PM's trusts are not re-applied: confidence is used as given;
    - contributions sum to μ within 1e-9 for every name, per pod, `prior` (always present), `momentum`, `clip`;
    - a pod with all views dropped has no entry, and the warning is logged;
    - a pod's own μ = μ − the other entries.
  - **Guardrails:** |μ| ≤ `max_abs_mu` always, also for a 1,000% view, with the `clip` entry; the short-horizon shrink moves toward p·π; `max_confidence` caps a c = 1 pod view, so it is **not** met exactly end to end.
  - **Universe:** uncovered names listed; spillover to a name without a view is non-zero and equals G·surprise; `not_in_universe` drop.
  - **Time:**
    - proposal after `as_of` → `LookAheadError`;
    - model `as_of` equal to or after `as_of` → `LookAheadError` (the equality case is tested);
    - `market.data_date ≥ as_of` → `LookAheadError`;
    - model older than `max_model_age_sessions` → `DataError`;
    - `expired` and `stale` drops reach `dropped`.
  - **Fail safe:** no views → μ = π, `prior_only` True, warning; empty universe → empty result.
  - **Outputs:** `views_by_pod`, `horizon_days` (c_eff-weighted; absent for spillover-only names), `counts`, `sigma_bl` symmetric and PSD.
  - **Properties** (hypothesis, D7):
    - contributions always sum to μ;
    - |μ| ≤ bound;
    - a single view at `max_confidence` moves exactly `max_confidence` of the way, before the output clip;
    - deterministic: the same call twice gives equal results;
    - permuting the proposals gives the same result.
- [x] Run → FAIL; implement; run → PASS; commit.

### Task 7 — Package API and docs — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 7"
- Files: `src/atlas/portfolio/__init__.py` (the docstring stays one line, `test_package_layout.py`), `docs/black-litterman.md` (new), `docs/pods.md` (only the Stage 41 lines). Tests: `tests/unit/portfolio/test_portfolio_package.py` (public API: the Stage 37 names plus the new ones; docstrings) and a new `test_the_black_litterman_page_explains_the_stage`: headings, and key names such as `max_abs_mu`, `max_confidence`, `view_basis`, `ExpectedReturns`, `prior_only`.
- [x] Failing tests → implement → PASS. `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src/atlas` clean. Commit.

### Task 8 — Real-lake smoke run (in-sample, read-only) — ticked 2026-12-17 (audit finding 1, D12); done by D11 (worklog entries "Task 8 …" and "Task 8 closed by decision D11")
- **Lake.** The main lake (`ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`) is read-only: nothing is written to it. No AuditLog or DuckDB writes there; any write goes to a scratch dir under `$TMPDIR`. Check this and record it.
- **Days.** Two in-sample days:
  - **2021-06-07**: the recorded Global Macro proposal; Systematic reliability < 1.
  - **2020-03-23**: the recorded Global Macro proposal; Systematic reliability 1, so many views reach the confidence cap.
- **Risk model.** `RiskModelStore(lake, cfg).read_snapshot(day)` must not be None. Assert and record its `as_of` (< day), its age in sessions and `config_hash` (2021: `427a1bf2360a`). Its ETFs are already in the snapshot: **do not call `extend_model`** unless an ETF of the proposals is missing (finding 19).
- **Caps.** `market` = `style_inputs(view)` at a `DataView` for the day (its `data_date` < day).
- **Pods:**
  - run the real Systematic pod (deterministic, no LLM) for the day, and record whether its IC came from the prior or a seed;
  - rebuild the Global Macro proposal from `../stage-40-macro-event-pods/artifacts/smoke-final/summary.json` (`proposal_id_for("global_macro", day)`);
  - add a **synthetic Fundamental L/S `total`-basis view set, labelled synthetic in every output**: 30 stocks chosen deterministically (e.g. the 3 largest per-listing caps in each of 10 sectors), 20 long with Q from +15% to +45% and 10 short with Q from −10% to −35% (deterministic grids), c from 0.4 to 0.8, horizon 63.
- **Run.** Both prior modes, `universe` = the snapshot's symbols.
- **Pre-registered checks** (`zero_alpha`, then also `equilibrium`). If any fails: **stop and ask the orchestrator before changing any reading.**
  - T1: over stocks without any view, the `fundamental_ls` contribution has |mean| ≤ 0.005 and |corr(contribution, β)| ≤ 0.3.
  - T2: `w_mktᵀ`(fundamental_ls + systematic contributions) is within ±0.01.
  - T3: every μ is finite with |μ| ≤ 0.5; the contributions' max sum error is ≤ 1e-9; `sigma_bl` is symmetric with min eig ≥ −1e-12·trace; the sector-relative rows sum to 0 (≤ 1e-12).
- **Report only:**
  - N names; views placed, dropped by reason, capped, clipped;
  - δ and the premium;
  - each pod's share of Σ|μ − π|;
  - the realised fraction `(p_kμ − p_kπ)/(Q_eff,k − p_kπ)` by pod (distribution);
  - the macro views' implied market move;
  - the tilt's implied market return `w_mktᵀπ_tilt`;
  - the per-sector sum of the Systematic Q and the realised `Pμ` vs Q;
  - the sign agreement of the Systematic views with their μ ordering within sectors;
  - the spillover distribution for no-view names;
  - timing.
- **Output** goes to `artifacts/smoke/report.txt` and `summary.json`. It is in-sample and not a performance claim.

### Task 9 — Verification and records (executor), then report — ticked 2026-12-17 (audit finding 1, D12); evidence: worklog entry "Task 9"
- [x] Run the brief's Verify `uv run pytest tests/unit/portfolio/test_black_litterman.py -q`, then `uv run pytest -q`, `make check` and `make test-integration`. Raw outputs go to `artifacts/`; read the exit lines.
- [x] Coverage of `views.py`, `black_litterman.py` and the new config and contract code: target 100% (branch). Report under `artifacts/`.
- [x] Mutation testing of `views.py` and `black_litterman.py` (mutmut as in Stages 38–40: scratch copy; survivors classified killable or equivalent, with reasons; killable ones killed by new tests). Summary in `artifacts/mutation/mutation-summary.md`.
- [x] Records:
  - `worklog.md` complete, listing every code file created or changed;
  - the `verification.md` Verification evidence block, with each acceptance criterion and its test names;
  - the `PROGRESS.md` handoff note draft (status stays `IN PROGRESS`);
  - Backlog changes, each with its reason:
    - resolved: **36 → 41** (R16 resolved; band Ω re-pointed to 54), **38 → 41 trust** (resolved by R5), **39 R5 → 41** (resolved by R7);
    - re-pointed: **38 → 41/43 max_gross** → 42/43; **38 A4** → 55 (root cause; the Q clip bounds it now); **Stage 18 covariance** → 42 (not applicable to 41: the factor Σ is positive definite and the gain form inverts only A);
    - closed: **Stage 04 D8 `View` source**, as not needed (the source is `PodProposal.pod`; agent trust is inside c);
    - new: pod-level trust definition, no double scoring (→ 54); correlated-view Ω (→ 54); per-pod calibration of shrunk Q and of `excess` views in equilibrium mode (→ 54); `prior_only` and the fund-day μ audit record (→ 55; `prior_only` also → 42); pre-mandate horizon to BL (→ 55); Stage 42 reads `views_by_pod`, per-pod μ and `horizon_days` (→ 42/43).
- [x] Commit `stage-41 (part 2): tasks 1–9, verification` (Rule 6A checks). Push; `git status -sb` level; check CI on the full SHA. Report to the orchestrator with the evidence.

### After Task 9 (orchestrator decides; roles act)
- The auditor (Sonnet 5.5, high) audits the whole stage under Rule 9.1 and writes the `#### Audit` block. On `FAIL`, the orchestrator assigns the fixes to the executor (test-first), and the auditor re-audits until `PASS`.
- On `PASS`, the orchestrator decides `DONE`. The executor then:
  - writes the final records: verification block, PROGRESS handoff note with the audit result, box ticked, `DONE`;
  - commits `stage-41: Views → Black-Litterman posterior`;
  - fast-forwards `main` (check `git merge-base --is-ancestor main HEAD` first);
  - re-runs `uv run pytest -q` and `make check` on the merged result;
  - pushes `main` and the branch; checks CI on the full SHA;
  - records the hashes and CI runs (a records commit on top, as in earlier stages).

## Decisions-log rows (for Task 0b)
Each row: `| 2026-12-16 | 41 | <decision> | <reason> |`. Link the plan.
1. **Stage 41 plan v2: readings R1–R18, decisions D1–D9; the 43 findings of the v1 review decided** ([plan § Review of v1](stages/stage-41-black-litterman/plan.md)). Reason: three read-only reviewers (maths, codebase fit, PIT/fail-safe/downstream) found 4 blockers in v1.
2. **R7 view basis per pod** (`PodConfig.view_basis`: Fundamental `total` → market-hedged alpha rows, Systematic `sector_relative`, Global Macro `excess`). A reading of the brief's "absolute views per ticker": each view stays a view on its ticker, on its pod's basis. Reason: under the brief's zero-alpha default, plain rows for total-return theses made BL forecast a market rally (simulation: no-view μ +2.2% to +8.8%, corr(μ, β) 1.000; hedged: +0.2%, −0.02), a market bet no pod proposed (spec §3.6, §9 beta band). `excess` keeps the literal row available.
3. **R5/R9 confidence:** `c_eff = min(max_confidence 0.95, trust × c)`, Ω from c_eff. The brief's "100% confidence → posterior equals the view" is built and tested on the Idzorek mapping itself. Reason: pods' c = 1 comes from `min(1, ·)` caps (and Systematic reliability 1 in all of 2020), not certainty; linear scaling is the brief's literal "trust scales the confidence" and the house form. Odds form rejected: it cannot weaken a c = 1 view of a low-trust pod (Rule 8.5 trade-off).
4. **R6 momentum tilt:** `grinold_alpha` at IC 0.01, horizon 21, in both prior modes (0 turns it off). Reason: the brief's "small momentum tilt"; the project's in-sample IC of momentum_12_1 is −0.023 (Stage 22 weight 0), the literature's long-run prior is positive; not tuned (Rule 8.3); calibration → 54.
5. **R12 point in time:** model and caps dates strictly before the decision day; views dropped `expired` (horizon elapsed) and `stale` (> 10 sessions); model older than 30 sessions → `DataError`; `universe` required. Reason: a model dated on the decision day includes that day's close (look-ahead); expired views are guesses (spec §3.6).
6. **R1 units:** views converted from compounded to arithmetic annual rates before BL, `Q_arith = (P/h)((1+Q)^(h/P) − 1)`. Reason: Σ is annualised linearly; compounded rates inflate longs and deflate shorts (+5%/21: +79.6% vs +60%).
7. **R3 reference reading:** π to printed precision, μ/M/Σ_BL vs mpmath at 1e-6 (and 1e-12), printed w* mandatory (USA 18.8, not the 29.3 quoted in hand-off 1, by He & Litterman's identity). Reason: the mpmath check shares P and Q with the code, so only printed posterior values pin the views.
8. **R2 pseudo-inverse:** eigen pseudo-inverse with an absolute cut-off `1e-12 × λ_max(PτΣPᵀ)`; numpy only. Reason: a relative cut-off erased a certain view when another had c = 1e-12; scipy is untyped and undeclared.
9. **Gate of record (Task 0):** two overlapping full runs on `43612e5`, both green (9139 passed, 92 deselected, exit 0); no solo re-run. Reason: overlap only adds load, which cannot make a failing test pass; the suite re-runs in Task 9, the audit and after the merge.

## Review of v1 → decisions (findings 1–43)
Numbering follows `artifacts/plan-review/journal.jsonl`: maths 1–15, codebase 16–30, PIT/downstream 31–43. A = accepted (as stated, or as modified here); R = rejected (with reason).

| # | Finding (short) | Decision |
|---|---|---|
| 1 | B1 total-return views on the zero-alpha prior spread a market bet | A — R7 `total` basis: hedged rows, alpha Q; Task 6 test; Task 8 T1/T2 |
| 2 | c = 1 common; odds trust cannot weaken it | A — R5 linear trust + `max_confidence` 0.95 |
| 3 | trust keyed by agent; Global Macro PM trust inside c | A — R5 note, pod-key validation, Backlog → 54 |
| 4 | compounded Q vs linear Σ | A — R1 `Q_arith` conversion, all views |
| 5 | Global Macro/Systematic Q already shrunk | A (record, not change) — R17; Task 8 pod shares; Backlog → 54 |
| 6 | expired/stale views; old model; default universe | A — R12 `expired`/`stale`/model age; R8 `universe` required |
| 7 | short-horizon shrink inert; 38 A4 not resolved | A — R9; 38 A4 re-pointed → 55 |
| 8 | outputs miss Stage 42/43 needs | A — R15 `views_by_pod`, `horizon_days`, per-pod μ (R10) |
| 9 | prior-only μ creates risk; silent pod loss | A — R13 `prior_only` + warnings; Backlog → 42/55; `momentum` source split (R10) |
| 10 | reference circular for views | A — R3(c) mandatory printed w*; (d) identities |
| 11 | readings depart from the brief | A — "Collisions and readings" section; own Decisions-log rows |
| 12 | Task 0 order (template before gate) | A — recorded deviation (Task 0b); gate confirmed by orchestrator |
| 13 | smoke day, no stock views, thresholds, stacking | A — Task 8 days pinned, synthetic `total` set, T1–T3, stacking reported; R18 |
| 14 | caps undated; ETF exposure dates | A — `market: StyleInputs` with `data_date` check (R12); ETF note |
| 15 | two more Backlog items → 41 | A — Task 9: Stage 04 D8 closed, Stage 18 re-pointed → 42 |
| 16 | B3 `view_basis` in BL config breaks the pod-set test | A — `PodConfig.view_basis`; no cross-validator; two-pod test |
| 17 | c = 1 common (Systematic reliability 1 in 2020) | A — R5 cap; Task 8 adds 2020-03-23 |
| 18 | `model.as_of == as_of` is look-ahead | A — R12 strict `<`; equality test |
| 19 | 2021 snapshots already have the ETFs | A — Task 8: no `extend_model`; assert hash |
| 20 | per-listing caps | A — R6 `caps / classes` |
| 21 | momentum horizon scale | A — R6 `grinold_alpha`, `momentum_horizon_days` 21 |
| 22 | zero-alpha posterior mixes alpha and total views | A — R7 (same as 1) |
| 23 | shrink inert | A — R9 (same as 7) |
| 24 | trust keying/double application | A — R5 (same as 3) |
| 25 | relative pinv cut-off; tiny/subnormal c; hypothesis flakiness | A — R2 absolute cut-off, `negligible_confidence`, D7 bounded and derandomised strategies, regression tests |
| 26 | contract registry, hashability, duplicate keys | A — R14, Task 2 files |
| 27 | scipy in `src` | A — numpy only (R2) |
| 28 | sector columns by name; dead NaN branch | A — R7 by name; R13 drops the branch |
| 29 | R3(c) values; identities | A — R3(c)(d) |
| 30 | smoke day ≥ 2021-06-07; docs test | A — Task 8 days; Task 7 page test |
| 31 | B1 basis (beta-hedged rows) | A — R7 (the chosen form) |
| 32 | B4 cut-off relative to A | A — R2 |
| 33 | float traps of the odds route | A — avoided: linear trust, c_eff ∈ [min, max] (R5); tests in Task 5 |
| 34 | c = 1 common, trust cannot weaken | A — R5 (same as 2) |
| 35 | per-listing caps | A — R6 (same as 20) |
| 36 | momentum units and sign | A — R6 units; sign: positive small IC 0.01 kept per the brief, contrary in-sample evidence recorded (Decisions row 4); no owner question (the brief's meaning is unchanged) |
| 37 | printed w* checkable; USA 29.3 wrong; PyPortfolioOpt not independent | A — R3(b)(c) |
| 38 | c-fraction only for a single view | A — R4 wording; single-view tests; Task 8 realised fractions |
| 39 | R10 vs R14 contradiction | A — `prior` always present (R10) |
| 40 | sector set S(i) and consistency | A — R7 definition; Task 8 per-sector Q sum |
| 41 | Global Macro PM trust double count | A — R5 (same as 3) |
| 42 | symmetrise M; PSD | A — R2, R15; tests |
| 43 | reference script gaps | A — R3 provenance; Task 3 |

No finding is rejected. Two suggestions are taken in a different form: (2/34) the odds form is replaced by linear trust instead of a piecewise form; (6) the reviewer's "make `universe` required in production" is applied everywhere. The owner is not asked a question: no decision changes the brief's meaning. Each reading is a Decisions-log row, and the literal alternatives stay available in config (`view_basis: excess`, `max_confidence: 1`, `momentum_ic: 0`).
