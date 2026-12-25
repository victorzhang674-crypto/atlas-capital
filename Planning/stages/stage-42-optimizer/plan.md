# Stage 42 — Portfolio optimizer (cvxpy) · Plan v2

> **v2 — complete, approved for execution by the orchestrator** (2026-12-23, part 4, `local_154b734e-d720-4063-b6cd-9458de8fb785`). It replaces v1 (`git show 7f65dcc:Planning/stages/stage-42-optimizer/plan.md`), which must not be executed: its review found 4 blockers, 34 major and 50 minor problems, all answered in "Review of v1 → decisions" below.
>
> **Amended 2026-12-23 (part 5, `local_fe2535e4-9ed2-44e9-884b-d352efb4bbc7`)** after the reviews of Tasks 2–5: Task 5b is new; R4.3, R10, R15 and Tasks 6, 7, 8, 13 and 14 carry small additions marked "(part 5)". No reading, limit or acceptance test was loosened.
>
> **Amended 2026-12-24 (part 6, `local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4`):** 13 decisions for Task 6, one more test in Task 7 and one item in Task 8, marked "(part 6)". No reading, limit, tolerance or acceptance test was loosened.

- **Brief:** [brief.md](brief.md). **Status:** `IN PROGRESS`. **Kick-off (owner):** "please plan, execute and audit stage 42" (2026-12-17); no review pause (Rule 9.5.2).
- **Roles (Rule 9):** orchestrator Opus 5.6 `xhigh` (plans, decides); executors Sonnet 5.6 `medium`, one at a time, one per part (P1–P6); auditor Sonnet 5.6 `high`.
- **Gate:** Stage 41 `DONE`; `uv run pytest -q` on `bdf572d` 9440 passed, exit 0 (`artifacts/gate-pytest-bdf572d.txt`). The merge of `main` (`3168274`) is re-checked in `worklog.md`.

**Goal:** turn each pod's proposal and the risk model into one fund book that meets every limit by construction, or keep the current book and raise an alert.

**Architecture:** level 1 sizes each pod alone inside its own risk budget. Level 2 nets the pod books and projects the sum onto the fund limits, only ever shrinking. `constraints.py` owns the limits (cvxpy form and numpy check), `vol_target.py` the risk numbers, `optimizer.py` the solves, the two levels, the report and the input builders.

## Global constraints (apply to every task)
- Weights are fractions of NAV, shorts negative. μ, Σ, vol, costs and borrow are **annual** inside the optimiser; the risk model is **daily** and is multiplied by `quant.features.sessions_per_year` (P = 252).
- Nothing hard-coded: limits and choices come from config. Numerical tolerances are module constants with a docstring.
- Test-first; no network or LLM; no `datetime.now()`; fresh `cp.Problem` per call, no caching between calls, sorted symbols, fixed solver settings (Stage 56 needs bit-identical reruns).
- Elementwise products use `cp.multiply` (`array * variable` is a matrix product in cvxpy and only warns).
- Family constraints are vectorised, never one constraint per name.
- When the plan leaves a real choice open, or a test cannot pass as written, **ask the orchestrator**. Never weaken a test.

## Readings and design — R1–R17

### R1 Covariance and units
- Σ is the **risk model's**, annual: `Σ = P·(X F Xᵀ + diag d)`, in factor form: `σ(w) = ‖[G Xᵀw ; √(P·d)⊙w]‖₂`, with `GᵀG = P·F`.
- `G` comes from `eigh(P·F)`: eigenvalues in `[−1e-12·max, 0)` are set to 0; anything lower raises `DataError`.
- Not `BLResult.sigma_bl`: the brief says "ex-ante via the risk model", Stage 44 measures with the same model, and the dense form is about 5× slower. `sigma_bl` differs by about τ in variance (τ/2 in vol).

### R2 Objective and λ (brief tasks 1, 4)
- **Production (vol-cap form):** `max μᵀw − Σκ_i·c·|w_i − w0_i| − γ·b·Σmax(−w_i, 0) − ε·‖w − w0‖²` subject to the constraints and the scalar cone `cp.norm(cp.hstack([...])) <= cap_used`.
- `λ_eff = dual / (2·cap_used)`, and 0 when `σ(w) < cap_used·(1 − _BIND_TOL)`. By KKT this is the brief's "λ calibrated to hit the target vol", in one solve.
- **Penalty form** (`risk_aversion > 0`, no cap) serves the closed-form tests and the OSQP fallback. The cap lives in one place, `cs.vol_cap`. `solve_mvo` needs **exactly one** of `cs.vol_cap` and `risk_aversion`, else `ValueError`.
- `ε = _TIE_BREAK = 1e-6` in production, a numerical constant, not tuned. Without it, level 1 is an LP with several optima when the vol cap is slack. (Hand-off 1 said 1e-8; that is below the solver's 1e-10 gap at real position sizes, so it would do nothing.) `solve_mvo(tie_break=0.0)` is the default, so closed forms stay exact.
- No other base risk aversion: a tuned λ would be a new parameter (Rule 8.3). Consequence, documented: when a gross or name cap binds before the vol cap, a zero-alpha hedge gets no weight.

### R3 Costs and borrow
- `c = backtest.costs.half_spread_bps / 1e4` one way; `κ_i = cost_aversion·P/h_i`, with `cost_aversion = 2.0` because a position is opened and later closed. `h_i` is the view horizon (`BLResult.horizon_days`); a held name with no view uses `held_horizon_sessions` (21, a judgement).
- Borrow `b = backtest.costs.borrow_gc_annual` applies to **shorts only** (deviation from the brief's `‖w‖₁`; a long pays no borrow fee).
- Costs stop a trade whose amortised cost exceeds its **risk-adjusted marginal** alpha: name i stays at `w0_i` iff `|μ_i − 2λ_eff(Σw)_i| ≤ κ_i·c` (borrow aside). A low-alpha name can still trade as a hedge.
- An internal cross between pods is charged in both pods. Market impact → Backlog (51).

### R4 Numerical contract
| Constant | Value | Use |
|---|---|---|
| `_MARGIN` | 1e-6 | Risk-cap limits given to the solver are moved inward by this (NAV units; relative for vol) |
| `_CHECK_TOL` | 1e-9 | Post-check tolerance at the true limits |
| `_ZERO_TOL` | 1e-9 | Below this a weight, a gross or a slack is nothing |
| `_SNAP_TOL` | 1e-7 | Snap to 0, or to the reference book |
| `_BIND_TOL` | 1e-5 | A limit this close is reported as binding |
| `_TIE_BREAK` | 1e-6 | R2 |

1. **Margin** goes on risk caps only: gross, net, beta, single name, sector, style, ADV, turnover, vol. It never crosses 0: `ub' = max(ub − M, 0)` for `ub ≥ 0`, `lb' = min(lb + M, 0)` for `lb ≤ 0`; a bound on the other side of 0 (`lb > 0`, `ub < 0`) simply moves inward by M. A band is tightened only if it is wider than 2M.
2. **Exact, no margin:** the netting box, side flags, shortability, shrink-only boxes.
3. **Pinned names are not variables.** Names that must be 0 are removed from the problem and written as exact `0.0`. Their closing trades still count: turnover gets a constant `turnover_offset = Σ_pinned |w0_i|`, unmodelled names included. One helper does this for every caller, `constraints.restrict` (part 5, R15); the post-check still runs on the **full** set, with the pinned names at 0.
4. **After an accepted solve:** clip to the exact box; snap within `_SNAP_TOL` to 0 and to the reference (`w0` at level 1, `s` at level 2); post-check at the true limits. If only the snapped book fails, use the clipped, unsnapped one.
5. "Non-empty" means gross > `_ZERO_TOL`.

### R5 Solvers
- Chain `portfolio.optimizer.solvers = [CLARABEL, SCS, OSQP]`. The brief names OSQP, so it stays (Rule 3).
- Every solve goes through one seam, `_run_solver(problem, solver) -> str` (the cvxpy status, or `"solver_error"` when `cp.error.SolverError` is caught). Tests patch this.
- Settings, as module constants: Clarabel `tol_gap_abs = tol_gap_rel = tol_feas = 1e-10`; SCS `eps_abs = eps_rel = 1e-9`, `max_iters = 100_000` (`eps` is ignored); OSQP `eps_abs = eps_rel = 1e-8`, `max_iter = 200_000`, `polish = True`.
- Accepted only if the status is `optimal` **and** the post-check passes. Anything else (`optimal_inaccurate` included) logs a warning `optimizer.solver_failed` (level, pod, solver, status), is added to `solver_attempts`, and moves to the next solver.
- `infeasible` counts as a solver failure when a known point (0 or `w0`) passes every constraint of that problem.
- **OSQP cannot solve the cone**, so it runs a QP form: at level 1, bisection on λ until σ is in `[(1 − vol_tolerance)·cap, cap]` (with no cap binding, the λ→0 solution); at level 2, the tracking-error QP without the vol cap, then scaling toward 0 to `t`. The same post-check applies. Phase-1 problems (R10) use the conic solvers only.

### R6 What each pod wants (decided in `pod_inputs`)
Each pod is sized on its **own pod-alone posterior** (`expected_returns` with that pod's proposal only). The joint μ would make one pod trade on another's views (Backlog D11). The per-pod μ and horizons are returned for Stage 43.

| Input | Pod treatment |
|---|---|
| Proposal or book dated after `as_of` | `LookAheadError` |
| Budget 0 | Closed, reason `zero_budget` |
| No proposal, and a standing request at most `black_litterman.max_proposal_age_sessions` old (part 10) | **`STANDING`**, no alert: normal between rebalances |
| No proposal and no usable request, non-empty book (part 10) | **Held** (`HELD_NO_PROPOSAL`), alert (says "too old" when it is) |
| A proposal and a standing request | The proposal; the request is ignored, also when the proposal is faulty |
| Views and `target_weights` together | **Held** (`HELD_MIXED_PROPOSAL`), exits applied, alert |
| `target_weights` given (also `{}` = go flat) | **Weight pod.** Older than `max_weight_proposal_age_sessions` (0 = same day): **held** (`HELD_STALE_WEIGHTS`), exits applied, alert |
| Views, at least one placed | **View pod**: placed names optimised |
| Views, none placed (`prior_only`) | **Held** (`HELD_NO_USABLE_VIEW`), alert; names follow the table below |
| Neither views nor weights | Goes flat; alert when that closes a name not in `exits` |

| Held name | Treatment |
|---|---|
| In `exits` | Closed, `exit` |
| View dropped as `expired`, `zero_confidence`, `negligible_confidence` | Closed, with that reason |
| View dropped as `stale`, `not_in_universe`, `no_sector`, `no_sector_peers` | Shrink-only, μ = 0 |
| In no view, weight or exit of a usable proposal | Closed, `not_proposed` (the `PodProposal` contract) |
| The same, but the proposal is older than BL's `max_proposal_age_sessions` | Shrink-only: a stale proposal says nothing about today |
| Not in the risk model (any pod) | Closed, `unmodelled` |

- **Held** means every remaining name is shrink-only (`w ∈ [min(0,w0), max(0,w0)]`) with μ = 0, solved like a view pod, so the pod's own caps hold and nothing grows. With slack caps the book comes back unchanged.
- An exit is per pod: pod A's exit of X leaves pod B's X alone.
- **`STANDING` (part 10, Task 8c): not due today, its last request stands.** The *request* is the pod's last level-1 book in today's weights, passed in `weights`; never its netted target, or the pod is cut again on every call. In this order: drop `closed` and unmodelled names; clip to the mandate (`max_weight`, side flags); clip each `shrink_only` name into `[min(0,w0), max(0,w0)]` (this clip holds for `WEIGHTS` pods too); multiply by `c = min(1, σ_p/σ, max_gross/gross)`, no solver, never up. A held name the request does not cover is closed as `not_proposed`, with an alert that names it. Turnover is measured from the current book.
- The caller passes a request only for a pod it knows was **not due**. A pod that was due and silent gets none: a missing input never leads to buying.
- **After a day without a usable word (part 10, B1):** when the pod was silent, sent a faulty proposal, or had a name clipped as shrink-only, what it held that day is its request from then on. It loses what the netting cut on that day (4–21% of its gross per missed day in simulation, once), and it does not buy back without a new proposal. The alternative, remembering the older request, would buy on the strength of a proposal the pod failed to renew. A pod whose solvers failed has a valid proposal: the caller sends that proposal again the next day.

### R7 Level 1
- **View and held pods:** R2 over the pod's free names, with `w0` = the pod's book, subject to per-name bounds, `Σ|w| ≤ mandate.max_gross` and `σ(w) ≤ σ_p`. Bounds are the intersection of the fund single-name caps, `mandate.max_weight`, the side flags, the ADV cap, shortability and any shrink-only box. 0 is always feasible.
- **Weight pods:** `target_weights × min(1, σ_p/σ(w), max_gross/gross)`; never scaled up. Name-level fund caps act at level 2.
- **Dust** (view and held pods): free names with `0 < |w| < min_position` are pinned to 0 and the pod is solved again until none is left, so the vol cap binds on the final book.
- **All solvers fail (part 10; S8):** the pod keeps `c ×` its book without its closed and unmodelled names (same `c` as a weight pod: no solver, risk only falls), `KEPT_SOLVER_FAILED`, an alert that gives `c` when it is below 1; the other pods continue.

### R8 Budgets and the vol target (brief task 4)
- `t = limits.target_vol_annual × regime.risk_scalar`. A budget is a **variance share**: `σ_p = √b_p·t`. Five uncorrelated pods at budget then give exactly `t`.
- **Level 2 enforces `σ(w) ≤ t` (part 10; S1).** It was `t_eff = √(Σ_p min(σ(w_p), σ_p)²)`, which is right only for uncorrelated pods and cut quiet correlated books on every call. Unused budget still goes to nobody: level 1 caps each pod and the netting box forbids growth. `t_eff`, `effective_target` and `OptimizerReport.target_vol` are removed.
- **No scale-up.** v1's factor k gave one pod's unused budget to the others, against the brief's "within the pod's risk budget" (that is the CIO's job, Stage 49), and could diverge. Hedging pods leave the fund below `t`; the report says so.
- `Σb_p ≤ 1 + 1e-9`, each in [0, 1], unique pod names, else `ValueError`.
- **De-grossing below the regime's 0.25 floor** (Stage 45) goes through the inputs: a `LimitsConfig` copy with a lower `target_vol_annual` or `max_gross`, which `optimize` reads from `config`. No multiplier argument is added here (Rule 4.3).
- **Accuracy:** `|σ/t − 1| ≤ 0.005` (relative) when `vol` is the only fund limit that binds. **`vol_shortfall`:** with `P = √(Σ_p pod_vols²)`, an alert with σ and `t` when `P ≥ (1 − vol_tolerance)·t` and `σ < (1 − vol_tolerance)·t`; not for `KEPT_BOOK`.
- This is accuracy **inside the model**. The stored models under-predict risk by 6–10% on average (bias 1.856 in 2020). Not corrected here (Stage 19's code; Rule 2.4). `docs/optimizer.md` and `verification.md` must say so.

### R9 Level 2: netting (brief task 3)
- `s = Σ_p w_p`. If `s` passes every fund check, including dust and `σ(s) ≤ t`, then `w = s` exactly, with no solve (`solver = None`).
- Otherwise minimise the tracking error `‖[G Xᵀ(w−s) ; √(P·d)⊙(w−s)]‖² / σ(s)²` subject to all fund families and the **netting box** `w_i ∈ [min(0,s_i), max(0,s_i)]`: no new name, no flip, nothing above what the pods want.
- Names with `|s_i| < min_position` are dropped as dust before any solve: the box means they can never reach the minimum. If what is left passes every check, it is the answer, again with no solve.
- Only names with `|s_i| > _ZERO_TOL` are variables. All books empty: no solve, `OPTIMAL`, `target_vol = 0`.
- **Dust:** same drop-and-re-solve. If a dust re-solve fails or is infeasible, keep the last accepted book, list the names in `dust_kept`, alert. (Part 10, B-4) In a fund with a relaxed limit, first set to 0 the small names that the fund does not already hold on that side: that only lowers turnover. If the book then passes the post-check it is accepted without a solve, those names go to `dust`, and only the rest stay in `dust_kept`. (B-5) If the request without its dust has no solution but the request itself passes every check, the request is the answer, with its small names in `dust_kept` and an alert. `dust_gross[pod]` reports each pod's gross lost to dust; alert above `dust_alert_share` of its level-1 gross.
- **Attribution (`pod_targets`):** for `s_i > 0` (mirror for `< 0`), pods on the side of `s_i` keep the share `f = (w_i − Σ_opposite)/Σ_same`; opposite-side pods keep their weight; for `s_i = 0` nobody changes. The targets sum to `w` and never exceed the level-1 books.
- `_net` is private. Stage 44 builds its own RESIZE from `ConstraintSet` (Rule 4.3).

### R10 Constraint families (brief task 2) and relaxation (brief task 5)
| Family (report name) | Rule | Kind |
|---|---|---|
| `gross` | `Σ\|w\| ≤ max_gross` | hard |
| `net_min`, `net_max` | band on `Σw` | hard |
| `beta_min`, `beta_max` | band on `Σβ_i w_i`, `β_i = Σ_{i,SPY}/Σ_{SPY,SPY}` from the risk model; no `fund.benchmark` row → `DataError` | hard |
| `single_long:<sym>`, `single_short:<sym>` | per name, ETFs included | hard |
| `sector:<name>` | `\|net\| ≤ max_sector_net`; stocks by `sectors_of`, sector SPDRs by `etf_sectors`; other ETFs are not sector-capped | hard |
| `adv:<sym>` | `\|w\| ≤ max_liquidation_days × liquidation_adv_frac × ADV/NAV`; unusable ADV → shrink-only against `w0` | hard |
| shortability | `w ≥ 0` if `is_shortable` is False. **Unknown** (absent or NaN): no new and no larger short, `w ≥ min(0, w0)`, with an alert when it touches a held or wanted short (part 10, S2) | hard |
| `vol` | `σ(w) ≤ t` | hard |
| `style:<name>` | `\|x_kᵀw\| ≤ max_style_exposure_sigma`, for the model's factors that are in `STYLE_NAMES` | soft |
| `turnover` | `Σ\|w − w0\| + turnover_offset ≤ max_turnover`, per call | soft |

- The 5%-of-ADV **order** cap is Stage 50's. VaR, CVaR and stress are Stage 44's.
- `binding_constraints` lists only families in this table within `_BIND_TOL` of their limit at the final book, plus `pod_gross:<pod>` and `pod_vol:<pod>`. Never pins, boxes or shortability. A relaxed limit is listed in `relaxations` only.
- **Breach names of the exact bounds (part 5):** `shortability`, with the symbol in `detail`; `box:<sym>` for a mandate side, a shrink-only name or the netting box; `adv:<sym>` for the unusable-ADV bound.
- **A relaxed value (part 5)** must be finite and not below the true limit, else `ValueError`: a NaN would switch the limit off in the post-check.
- **Relaxation** (level 2 only; `relaxation_order = [turnover, style]`, first = given up first). When the full problem is infeasible, one pass from the most important soft family to the least:
  1. *style*, turnover dropped: minimise the largest slack, then, holding it, the sum of slacks (one slack per style);
  2. *turnover*, styles held at their relaxed limits: minimise the slack;
  3. solve the main problem.
- **Slacks are measured from the limit that the solver holds, `limit − M` (part 10, B-3).** For each slack `s* > _ZERO_TOL`: record `Relaxation(constraint, limit, relaxed_to = limit + s* + M)`; the solver gets `relaxed_to − M`; the post-check uses `relaxed_to`. A slack at or below `_ZERO_TOL` keeps the true limit, and nothing is recorded for it. There is no retry: it listed innocent limits and missed the phases themselves. The recorded values do not change by more than 1e-9.
- A family missing from `relaxation_order` is never relaxed. Phase 1 infeasible, or every solver failing in phase 1 → **`KEPT_BOOK`**. (Part 10, B-2) If phase 1 succeeds and no solver finishes the main problem, the **last phase-1 book** is used: clipped, post-checked at the relaxed limits, taken through the dust rule, `RELAXED`, with phase 1's solver in the report and an alert that it meets every limit but is not the closest book to the request. It is `KEPT_BOOK` only if that book fails the post-check.
- **`KEPT_BOOK`:** the target is `w0` exactly, `pod_targets =` the current books, `pod_books` and `pod_vols` stay the level-1 ones (part 10: what a pod asked for on a kept day must not be lost, or its older request comes back), `closed` and `dust` empty, at least one alert, and an error log `optimizer.kept_book`. Exits are **not** applied (the brief: "keep the current book"); the alert names them.

### R11 Fail safe and point in time
Checked before any solve:
- `model.as_of < as_of` else `LookAheadError`; age above `portfolio.black_litterman.max_model_age_sessions` → `DataError`, sessions counted as in `black_litterman._check_times`. One key for both steps.
- `regime.as_of == as_of` and `regime.data_date < as_of`; `market.as_of == as_of`; each pod book and proposal dated ≤ `as_of`. Later than allowed → `LookAheadError`; an older regime or market date → `DataError`.
- NAV > 0; finite μ, weights, books; horizons ≥ 1; budgets as in R8. Bad → `ValueError`.
- ADV that is NaN, infinite, ≤ 0 or covers too few sessions is unusable (R10), not an error.
- Data errors raise; Stage 55 turns a raise into "no new risk". Only infeasibility and solver failure give `KEPT_BOOK`.

### R12 Alerts
Alert channels are Stage 62's. Here an alert is an entry in `report.alerts` plus a structlog line: error for `kept_book`, warning otherwise. No audit event (Stage 55).

### R13 Contracts (`atlas.core.types.portfolio`, exported, one `SAMPLES` entry per model)
- `OptimizerStatus`: `OPTIMAL`, `RELAXED`, `KEPT_BOOK`.
- `PodStatus`: `OPTIMIZED`, `WEIGHTS`, `WEIGHTS_SCALED`, `STANDING` (part 10), `FLAT`, `HELD_NO_PROPOSAL`, `HELD_MIXED_PROPOSAL`, `HELD_STALE_WEIGHTS`, `HELD_NO_USABLE_VIEW`, `ZERO_BUDGET`, `KEPT_SOLVER_FAILED`.
- `Relaxation{constraint, limit, relaxed_to}`, `relaxed_to > limit`.
- `OptimizerReport`:
  - the brief's fields: `status`, `binding_constraints`, `ex_ante_vol: float ≥ 0 | None`, `beta: float | None`, `relaxations`;
  - fund: `as_of`, `fund_target_vol > 0` (`t`, the cap; `target_vol` removed in part 10), `risk_scalar` in (0, 1] (the tighter [0.25, 1] is enforced by `RegimeState`, which is what `optimize` takes), `gross`, `net`, `turnover`, `solver: str | None`, `solver_attempts: tuple[NonEmptyStr, ...]`, `model_as_of: date`, `model_age_sessions: int ≥ 0`;
  - pods: `pod_status`, `pod_books`, `pod_targets`, `pod_vols`, `pod_vol_budgets`, `pod_risk_aversion`, `dust_gross` (all `NameMap`);
  - `closed: NameMap[tuple[Symbol, ...]]` (reason → names), `dust` (names dropped as dust at either level and absent from the final book), `dust_kept`, `alerts`.
- Validators: `OPTIMAL` ⇒ no relaxation; `RELAXED` ⇒ at least one; `KEPT_BOOK` ⇒ at least one alert; `ex_ante_vol` and `beta` are None only for a `KEPT_BOOK` that holds an unmodelled name.
- `TargetPortfolio` is unchanged: `weights` (non-zero only), `hedges = {}`, `expected_vol`, `expected_beta`.

### R14 New limits and config
- `limits.max_turnover: 1.00`, in (0, 10]: a judgement, not tuned. It is half the maximum gross, so a full build from cash takes at least two runs, and it stays above Stage 49's 15% review trigger. It caps one call, not one day. Calibration → Backlog (54).
- `limits.min_position: 0.0025`, in [0, 1), the brief's dust size; must be below both single-name caps.
- `portfolio.optimizer` (`OptimizerConfig`), YAML value = code default, a comment on every key:

| Key | Default | Bounds |
|---|---|---|
| `solvers` | `[CLARABEL, SCS, OSQP]` | non-empty, unique, these three names |
| `cost_aversion` | 2.0 | (0, 10] |
| `borrow_aversion` | 1.0 | [0, 10] |
| `held_horizon_sessions` | 21 | int 1–504 |
| `relaxation_order` | `[turnover, style]` | unique, these two names, may be empty |
| `vol_tolerance` | 0.005 | (0, 0.1] |
| `max_weight_proposal_age_sessions` | 0 | int 0–252 |
| `dust_alert_share` | 0.25 | (0, 1] |
| `etf_sectors` | the 11 SPDRs (below) | `FrozenMap[str, str]`; values must be in `quant.risk_model.factor_model.sectors` (`AtlasConfig` validator) |

XLB Materials, XLC Communication Services, XLE Energy, XLF Financials, XLI Industrials, XLK Information Technology, XLP Consumer Staples, XLRE Real Estate, XLU Utilities, XLV Health Care, XLY Consumer Discretionary.

**`etf_sectors` is a whole collection (part 5),** like the pods and the universes: when `fund.yaml` sets it, the code default is dropped, so the file's map is the map and deleting a line removes that ETF. Without this no config could narrow `factor_model.sectors` (CI on `c225900`: 7 errors in `test_phase2_run.py`). The YAML comment says what a deletion costs: that ETF no longer counts in any sector cap. The unknown-sector check stays strict.

### R15 Public interface
```python
# constraints.py  (imports nothing from optimizer.py)
@dataclass(frozen=True)
class MarketInputs:            # as_of; nav (USD); adv_usd: pd.Series (NaN = unusable); shortable: pd.Series[bool]
@dataclass(frozen=True, eq=False)
class ConstraintSet:           # symbols (sorted), lower, upper (exact boxes and capped bounds kept apart), betas, sectors, styles,
                               # factor form, w0, turnover_offset, vol_cap, and one field per family limit (None = family absent)
def build_constraint_set(symbols, model, market, *, w0, config, vol_cap=None, mandate=None, shrink_only=frozenset(),
                         box=None, turnover_offset=0.0) -> ConstraintSet
    # mandate=None: fund level, every family of R10. mandate given: pod level, only the per-name bounds, `gross` = mandate.max_gross and `vol`.
    # box: (lower, upper) Series, the exact netting box, intersected with the bounds. Limits are read from config.limits.
def cvxpy_constraints(w, cs, *, drop=frozenset(), relaxed=None) -> dict[str, list[cp.Constraint]]
def check_constraints(weights: pd.Series, cs, *, relaxed=None) -> tuple[Breach, ...]
def active_constraints(weights: pd.Series, cs) -> tuple[str, ...]
def restrict(cs, pinned) -> ConstraintSet          # (part 5) the set without `pinned`; adds their |w0| to turnover_offset
def soft_expressions(w, cs) -> dict[str, tuple[cp.Expression, float]]   # (part 5, Task 7) report name -> (value, true limit)
    # the one definition of `turnover` and each `style:<name>`: cvxpy_constraints and the phase-1 problems of Task 10 both use it

# vol_target.py
def target_vol(limits, regime: RegimeState, *, as_of) -> float
def pod_vol_budgets(budgets: Mapping[str, float], fund_target: float) -> dict[str, float]
def effective_target(pod_vols, pod_budgets) -> float
def factor_form(model, symbols, *, periods) -> FactorForm        # x, g, specific_vol; .vol(w)
def ex_ante_vol(model, weights: pd.Series, *, config) -> float    # atlas.quant.risk_model.analytics.portfolio_risk
def benchmark_betas(model, symbols, benchmark) -> pd.Series

# optimizer.py
@dataclass(frozen=True, eq=False)
class PodInput:                # pod, status, budget, mandate, book, mu, horizon_days, shrink_only, weights, closed: Mapping[str, str], alerts, book_as_of, proposal_as_of
@dataclass(frozen=True, eq=False)
class OptimizerResult:         # target: TargetPortfolio, report: OptimizerReport, pod_mu, pod_horizons
def solve_mvo(mu, cs, *, risk_aversion=None, costs=None, borrow=0.0, tie_break=0.0, pinned=frozenset(), solvers=..., vol_tolerance=...) -> MVOSolution
    # (part 5) names whose exact box is {0} are pinned as well; the two defaults are OptimizerConfig's, and `optimize` passes the config's values
def optimize(pods: Sequence[PodInput], model, market, *, as_of, regime, config=None, calendar=None) -> OptimizerResult
def pod_posteriors(proposals, model, *, as_of, universe, market=None, trust=None, config=None, calendar=None) -> dict[str, BLResult]
class StandingRequest:         # (part 10) weights, proposed_on, horizon_days, shrink_only
def standing_request(report, pod, *, book, proposed_on, horizon_days, marks=None) -> StandingRequest   # (part 10, Task 14)
def pod_inputs(proposals, posteriors, books, *, as_of, config=None, budgets=None, standing=None, calendar=None) -> tuple[PodInput, ...]
def market_inputs(view, symbols, *, nav, as_of) -> MarketInputs
```
- `check_constraints` reuses `exposure_summary` (skipping `UNCLASSIFIED`) and `factor_exposures`. The ADV-coverage rule moves into one helper in `quant/metrics/liquidity.py`, used by `liquidity_from_view` and `market_inputs`.
- `pod_inputs` covers every configured pod that has a proposal or a non-empty book. `views_by_pod.get(pod, ())`: a pod with no placed view has no key.
- The caller keeps `w0 = Σ` pod books. Reconciling it with the ledger is Stage 52's.

### R16 Out of scope
Kelly, cost hurdle, stops, hedges (43); RESIZE, VaR/CVaR, stress (44–46); CIO budgets (49); order caps (50); impact (51); audit events (55); alert channels (62); the risk-model bias (owner, 2026-12-24: a checkpoint after Stage 43 is `DONE` and before Stage 44 starts).

### R17 Deviations from the brief (list them in the hand-off note)
- **Objective and solvers:** borrow on shorts only, the brief's `‖w‖₁·borrow` read with a rate of 0 on longs (R3). λ through the cone's dual (R2). A tie-break term is added (R2). SCS is added, and OSQP comes last, on a QP form that at level 2 is an approximation with an alert (R5; Task 8b, M4).
- **Vol target:** the brief says "scale to `target_vol × risk_scalar`". The fund is capped at `t` and never scaled up to it; a shortfall is reported (R8).
- **Level 1:** the brief optimises every pod. Weight pods are only scaled down (R7), and so is a pod that is not due and asks for its last level-1 book (`STANDING`, part 10, R6).
- **Dust:** a position below 0.25% can survive, listed in `dust_kept` with an alert, when the re-solve without it fails (R9).
- **Shortability:** `is_shortable = False` bars every short, as in the brief. Where it is **unknown**, a held short may stay but not grow (part 10, R10).

Checked against the brief in part 10. An executor that finds another adds it here through the orchestrator, and the auditor compares this list with the brief and the code.

### R18 Items hand-off 3 left open, settled (part 4)
1. **Scaled Σ and realised vol (S:M10).** Task 6 tests that a model with Σ × c² gives weights × 1/c, which shows that a bias-corrected model can be injected later without touching this stage. The smoke run reports each book's realised vol over the next 21 sessions next to the ex-ante figure: in-sample, report only, never used to choose a value.
2. **De-grossing below 0.25 (S:m5).** Through `LimitsConfig` (R8). It goes into the Stage 45 hand-off note.
3. **Dust-pass count (T:m6).** Not a report field. The timing test counts calls to the `_run_solver` seam with a spy and checks `report.dust`, so the contract carries nothing that only a test reads.
4. **Hypothesis tests in the mutation run (C13, T:m5).** Every hypothesis test is named `test_property_*`; mutmut runs with `-m "not timing" -k "not test_property_"`. The deterministic tests must carry the kills.

---

## Files

| File | Holds |
|---|---|
| `src/atlas/portfolio/constraints.py` | `MarketInputs`, `ConstraintSet` and its builder, the cvxpy families, the numpy check, the active set. Imports nothing from `optimizer.py` |
| `src/atlas/portfolio/vol_target.py` | Vol target, budgets, factor form, ex-ante vol, betas |
| `src/atlas/portfolio/optimizer.py` | `solve_mvo`, `_run_solver`, level 1, level 2, relaxation, dust, `optimize`, the input builders |
| `src/atlas/core/types/portfolio.py` | `OptimizerStatus`, `PodStatus`, `Relaxation`, `OptimizerReport` (R13) |
| `src/atlas/core/config.py`, `config/limits.yaml`, `config/fund.yaml` | R14 |
| `src/atlas/quant/metrics/liquidity.py` | The shared ADV-coverage helper (R15) |
| `tests/unit/portfolio/opt_world.py` | The synthetic world and the independent oracle (Task 5) |
| `tests/unit/portfolio/test_optimizer.py` | **The brief's Verify file:** brief tasks 1–6 and the acceptance test |
| `tests/unit/portfolio/test_constraints.py`, `test_vol_target.py`, `test_optimizer_config.py`, `test_optimizer_inputs.py`, `test_optimizer_docs.py` | Helpers, config, builders, docs |
| `tests/unit/core/types/test_types_optimizer_report.py` | The contract |
| `docs/optimizer.md` | The maths, the readings, the limits of the model |

**Brief → plan.** Task 1 (closed form) → Task 6. Task 2 (families) → Tasks 5, 7. Task 3 (two-level) → Task 8. Task 4 (vol ±0.5%) → Task 9. Task 5 (relaxation) → Task 10. Task 6 (500 names < 3 s) → Task 13. Dust → Task 11. Acceptance → Task 12. Output contracts → Task 3.

## How to work (every executor)
- **Start:** `get_session` "self" must show `claude-sonnet-5-6` / `medium`; say so in the Rule 0 line. Read `Project.md`, the head of `PROGRESS.md`, `brief.md`, this plan's Global constraints and R1–R18, and your part. You do not need the hand-off files.
- **Findings:** tasks cite review findings as `C…` and `C:M…` codebase, `T:…` testability, `N…` maths, `S:…` safety. Before a task, print the ones it cites (`python3 Planning/stages/stage-42-optimizer/artifacts/plan-review/show_findings.py testability:M8 maths:N20`). They hold measured numbers and traps. **Where a finding's fix and this plan differ, the plan wins.**
- **Each task:** write the tests, run them and see them fail for the right reason, implement, run them green, refactor. Then one `worklog.md` entry: role, chat, tests added, the red and the green run, files touched, trade-offs.
- **Commits:** one per task on this branch, `stage-42 (part k): task n — <what>`, after reviewing the staged diff (Rule 6A.2). Push at the end of the part, check CI on the full SHA, and record it. A run cancelled by a newer push is not a failure.
- **End of a part:** the part's own tests, `uv run mypy src/atlas`, `uv run ruff check .` and `uv run ruff format --check .` are green; the full suite is run at the end of P2, P4 and P6. Then report to the orchestrator: commits, results, anything odd.
- **Ask, do not guess** (`SendMessage`, one short question, end the turn) when a test cannot pass as written, a number disagrees with the plan, or a choice is open. Never loosen a tolerance on your own.
- **Environment:** prefix `uv` with `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` (drop `UV_NO_SYNC` for Task 1). Commands over about 2 minutes run in the background.

---

## Part P1 — records, dependencies, config, contract, risk numbers, constraints core, `solve_mvo`

### Task 0b — Records (the existing executor)
- [ ] Save the finding printer as `artifacts/plan-review/show_findings.py`: the script in `handoffs/handoff-3.md`, "Environment notes", with the ids read from `sys.argv` and the journal path taken relative to the script's own folder. Check that `safety:M10` prints.
- [ ] Commit this `plan.md` unchanged. Add the Decisions-log rows and the Backlog rows below to `PROGRESS.md`. Update its "Last updated" line.
- [ ] `verification.md`: the two `claude-sonnet-5-5` mentions become `claude-sonnet-5-6`. Old `worklog.md` entries stay as they are.
- [ ] Commit `stage-42 (part 4): plan v2, decisions`; push; check CI.

### Task 1 — Dependencies
- [ ] Red: `tests/unit/test_dependency_floors.py::test_cvxpy_and_solvers_are_runtime_dependencies` (cvxpy, clarabel, scs and osqp are in `[project].dependencies` with a floor).
- [ ] Add `cvxpy>=1.9`, `clarabel>=0.11`, `scs>=3.2.4`, `osqp>=1.0`, with a comment naming Stage 42: the solvers are listed by name because the config names them. `uv lock`, `uv sync --group dev` (`allowed_domains`: pypi.org, files.pythonhosted.org).
- [ ] Record the resolved versions. **numpy and scipy must not move** (2.5.4 and 1.18.1); if they do, ask.
- [ ] `cvxpy.installed_solvers()` lists CLARABEL, SCS and OSQP. `uv run mypy src/atlas` is clean. Add the mypy override of C6 (`disallow_untyped_defs`, `disallow_incomplete_defs`) for the three modules when the first of them exists: `warn_unused_configs` rejects it earlier.

### Task 2 — Config (R14; C3, C8)
- [ ] `limits.max_turnover` and `limits.min_position`: defaults, bounds, `min_position` below both single-name caps, YAML = default, a comment on each key, the `LimitsConfig` docstring.
- [ ] `OptimizerConfig` as `portfolio.optimizer`: every key and bound of R14, unique lists, `etf_sectors` as a `FrozenMap[str, str]` with normalised tickers, and the `AtlasConfig` check that each value is a sector of the risk model.
- [ ] `test_optimizer_config.py` mirrors `test_black_litterman_config.py`: defaults, shipped = defaults, key set = `model_fields`, each bound from both sides, a file override and an env override. The comment scanner keeps lines with exactly four spaces of indent.
- [ ] `test_every_config_key_is_written_in_yaml`, `test_every_yaml_key_has_a_comment` and `test_repo_backtest_profile_fully_populated` stay green.

### Task 3 — Contract (R13; C1, C15)
- [ ] `test_types_optimizer_report.py`: each validator from both sides with its message; JSON round-trip; immutability; upper-case enum values; `target_vol = 0` allowed; `None` vol or beta rejected unless `KEPT_BOOK`.
- [ ] Exports (`test_types_exports.py`) and one `SAMPLES` entry per exported model (`Relaxation`, `OptimizerReport`) in `test_types_roundtrip.py`.

### Task 4 — `vol_target.py` (R1, R8; T:m8, N13)
- [ ] `factor_form`: rebuilds `P·model.cov()` to 1e-12 (relative); a rank-deficient F works; an indefinite F raises `DataError`.
- [ ] `ex_ante_vol` equals `portfolio_risk(...).annual_vol` and `√(wᵀΣw)` to 1e-12; an empty book gives 0.
- [ ] `benchmark_betas` equals `Σ_{i,SPY}/Σ_{SPY,SPY}` from `model.cov()`; SPY's own beta is 1; no SPY row raises `DataError`.
- [ ] `target_vol`: 0.10 × {1, 0.5, 0.25} = {0.10, 0.05, 0.025}; a regime dated after `as_of` raises `LookAheadError`, before it `DataError`; `data_date ≥ as_of` raises `LookAheadError`.
- [ ] `pod_vol_budgets`: budgets {0.36, 0.64} at t = 0.10 give {0.06, 0.08}; a sum of 1 + 1e-6 and a negative budget raise `ValueError`.
- [ ] `effective_target`: vols {0.06, 0.05} with budgets {0.06, 0.08} give √(0.0036 + 0.0025) = 0.0781025; a pod above its budget counts at its budget; no pods give 0.

### Task 5 — `opt_world.py` and the constraints core (R4, R10; T:B1, T:M3, T:M4, T:m1, N1, C7, C9, C10)
- [ ] **`opt_world.py`** (a helper module, like `bl_world.py`; dates `MODEL_DAY`, `AS_OF` from there):
  - `risk_model(n, *, seed, sectors, styles, x=None, specific=None, etfs=("SPY",))`: a valid `RiskModel` with `F = AAᵀ + εI`; `x` and `specific` can be set by hand; `diagonal_model(specific)` has zero style and sector exposure and a negligible market factor;
  - `loose_limits(**over)`: `max_gross` 5, single caps 1, net ±1, beta ±2, sector 1, style 5, turnover 10, `min_position` 0, `target_vol_annual` 0.99, very large ADV;
  - builders `market(...)`, `regime(scalar)`, `world500(seed)` (thin; Task 13 completes it). `view_pod`, `weight_pod` and `held_pod` need `PodInput`, so Task 8 adds them (part 5);
  - **`Oracle`**: first-principles numpy on the dense `P·model.cov()`. Gross, net, single names; beta from the SPY column; sector sums from the generator's own labels plus `etf_sectors`; `X[:, k]ᵀw`; ADV; shortability; turnover; `√(wᵀΣw)`. It imports nothing from `atlas.portfolio.constraints` or `vol_target`.
- [ ] **Builder:** sorts symbols; maps sector SPDRs to sectors and leaves other ETFs uncapped; raises `DataError` without SPY; unusable ADV (NaN, 0, negative, infinite) gives a shrink-only box against `w0`; a name missing from `shortable` is not shortable; styles are only the model's factors in `STYLE_NAMES`; `mandate` given builds the pod-level set; `box` is intersected.
- [ ] **Margin (R4.1):** `net_min = 0` stays 0; `net_max = 0.40` becomes 0.399999; `net_min = 0.3` becomes 0.300001; a band no wider than 2e-6 is untouched; boxes, sides and shortability never move.
- [ ] **`check_constraints`:** one `Breach` per breached limit with the right name, value and threshold; none for a feasible book; `relaxed` limits are honoured. It agrees with the oracle on 200 seeded random books, feasible and not.
- [ ] **`active_constraints`:** hand-built books at, just inside (5e-6) and clearly inside (1e-4) each limit; never lists pins, boxes or shortability.
- [ ] The cvxpy families of this task: bounds, gross, net, vol. Family constraints are vectorised.

### Task 5b — Fixes from the reviews of Tasks 2–5 (part 5)
The reviewers found no wrong number and no breached limit, but 51 of 91 injected faults in `constraints.py` survived its tests. Their findings are in `artifacts/step-reviews/tasks-2-5-journal.jsonl` (ids T4-…, TS-…, T5-…). All are accepted except T4-2.
- [ ] **Code, test-first:** `factor_form` and `benchmark_betas` refuse duplicated symbols, `ValueError` (T4-1). `_check_relaxed` refuses a value that is not finite or is below the true limit, in both `check_constraints` and `cvxpy_constraints` (T5-1).
- [ ] **Oracle and helpers:** a NaN shortable flag means not shortable, in `market()` (which keeps the NaN) and in the `Oracle` (TS-7); `Oracle` refuses a non-finite weight (TS-8).
- [ ] **Tests:** TS-1 (pod-level check and active set), TS-2 = T5-2 (long-short and all-short solves that must bind), TS-3 (box intersections), TS-4 (the 1e-9 tolerance on every family and exact bound, both sides), TS-5, TS-6, TS-9, TS-10, T5-3 (NAV in the ADV cap; every hard family refused in `relaxed`), T4-3 (63 sessions; a budget sum of 1 + 2e-9).
- [ ] **Random books (TS-11):** at least 40 distinct, non-zero clean books by the oracle, and at least 5 breaching books per family, some just past a single limit.
- [ ] **Guards the reviewers called low value,** cheap now and needed by Task 16: duplicated symbols in `weights` and in `w0`, a negative `vol_cap`, an infinite NAV, a name with a negative beta.
- [ ] **Proof:** each new test is seen to fail against the fault it names (inject it in a scratch copy, never in the tree). The worklog lists fault → test. A fault left alive is listed with a reason.
- [ ] **T4-2 → Backlog:** `portfolio_risk` takes the square root of a rounding-negative variance when F is singular (`ValueError: math domain error`). Stage 19's code; it fails safe and was not reachable with the shipped settings (0 of 5,000). State it in the `ex_ante_vol` docstring; every `opt_world` F stays strictly positive definite.

### Task 6 — `solve_mvo` and the closed forms (brief task 1; R2–R5; T:M2, T:M3, T:m3, N2, N6, N10–N12, N19, C14, C16, S:M5, S:M9, S:m6)
**Structure (part 5).** `restrict` in `constraints.py` first (R15), test-first: it equals the set built on the remaining names, with the offset increased. Then **one** solver chain, which takes the problem, its solver-specific form and its post-check, and which Tasks 8 and 10 reuse for the tracking-error and phase-1 problems: do not write a second chain later. A solution that is not finite is a failed solver, tested by name (a NaN passes every `>`). A true infeasibility (no known point passes) is returned as such, apart from "every solver failed".

**Decisions for Task 6 (part 6, `local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4`).** They settle what R4, R5 and R15 leave open. No reading, limit or tolerance changes.
1. **Which sets the tests use.** The cvxpy forms of beta, sector, style and turnover come with Task 7, so a fund-level set raises `NotImplementedError` until then. `solve_mvo` gets no `drop` argument to avoid that. Tests (a)–(l) use **pod-level** sets (`mandate=PodMandate(max_gross=4)`, or tighter where gross must bind). The turnover part of (j) is tested here through `restrict` and `check_constraints` on a fund-level set; Task 7 adds the solve.
2. **`restrict`** refuses a pinned name that is not in the set, or whose exact box does not contain 0 (`ValueError`). It equals the set built on the remaining names field by field, `turnover_offset` apart.
3. **`MVOSolution`** (frozen): `outcome` (`solved`, `infeasible`, `solver_failed`), `weights` (a Series over **all** names of `cs`, pinned ones exactly `0.0`; `None` unless solved), `vol` (annual, of the returned weights), `risk_aversion` (`λ_eff`, or the given one in the penalty form), `objective`, `solver`, `attempts` (one entry per try, solver and status). `objective` comes from one numpy function over all names, pinned ones included, evaluated at the returned weights; it is never the solver's own value. The tests compute it independently.
4. **No division by zero.** `solve_mvo` needs `vol_cap > _ZERO_TOL` or a finite `risk_aversion > 0`, else `ValueError`. When every name is pinned there is no solve: the zero book if it passes the post-check (`solver = None`), else `infeasible`.
5. **The chain knows nothing about MVO.** For each solver it is given a function that builds and solves that solver's form and returns a status and a candidate; an `accept` function (clip, snap, post-check) that returns the book or the breaches; the known points; and the labels for the log. It returns outcome, book, solver and attempts. Task 8 reuses it for the tracking error, Task 10 for phase 1 (other variables, no OSQP). `_run_solver` stays the only place that calls `problem.solve`.
6. **Infeasible.** A known point (0, then `w0`, over the free names) counts when it meets every constraint **of the problem that was solved**, margins included (`constraint.value(1e-9)` at that point). Then `infeasible` is a solver failure and the chain goes on. Otherwise the first `infeasible` is the answer. `infeasible_inaccurate`, `unbounded` and `user_limit` are failures.
7. **Order of the clean-up:** clip to the exact box, snap to 0, snap to the reference where the reference lies inside the box. If the snapped book fails the post-check, try the clipped one; if that fails too, the solver has failed.
8. **OSQP (last in the chain); replaced by Task 6d, item 1 (part 7).** First λ = 0 (with the tie-break): if σ ≤ `cap_used`, that is the answer and `λ_eff = 0`. Otherwise bracket λ by doubling and bisect on log λ until σ is in `[(1 − vol_tolerance)·cap, cap_used]`. A module constant bounds the number of solves; reaching it is a failure. One problem with a λ parameter inside the call is fine; nothing is kept between calls.
9. **No setting may depend on the clock or on the number of cores** (Stage 56 needs bit-identical reruns). Clarabel `max_threads = 1` (its default 0 means all cores). OSQP's adaptive rho updates by iteration count, never by time: pin its interval if the default is time-based. No time limits.
10. **Check that every setting is honoured, not ignored,** as `eps` is by SCS: OSQP 1.1 calls its option `polishing`, not `polish`, and cvxpy may or may not translate it. One test per solver asserts what the solver really receives, or shows the effect.
11. **Every solved book is also judged by the `Oracle`** (limits set to the pod's), not only by `check_constraints`.
12. **Report with the results:** every Clarabel result at 1e-10 that is not `optimal`, with its status and test. Do not loosen a tolerance; if a closed form misses its tolerance, ask.
13. **What "to 1e-6" means in (b) and (g)** (the executor's question): `max|Δw| ≤ 1e-6` in **NAV units**, the unit of `_MARGIN` and the measure of finding N6; only (a) says relative. On a linear objective under a vol cap the weights are only as good as the square root of the solver's gap, while the objective, σ and λ are accurate to the gap itself. So (b) and (g) also assert the objective (`σ′·√(μᵀΣ⁻¹μ)`, halved in (g)) and σ(w) = σ′, each within 1e-9, and in (g) that `λ_eff` halves within 1e-5 relative. Clarabel stays at 1e-10.

All with `loose_limits()` unless stated; each closed-form test also asserts that the active set is exactly what it should be.
- [ ] (a) **Penalty form,** no costs, no borrow: `w = Σ⁻¹μ/(2λ)` at λ = 5, to 1e-6 relative.
- [ ] (b) **Cap form:** `w = σ′·Σ⁻¹μ/√(μᵀΣ⁻¹μ)` with `σ′ = cap·(1 − 1e-6)`, to 1e-6; `λ_eff = √(μᵀΣ⁻¹μ)/(2σ′)` to 1e-5; a test pins the scalar cone form and `dual/(2·cap_used)`.
- [ ] (c) **Equivalence** with gross and vol both binding and `λ_eff ≥ 1e-3`: the penalty form at `λ_eff` gives the same book within 1e-5 and the same objective within 1e-9.
- [ ] (d) μ = 0 and w0 = 0 with costs give exactly 0. (d′) Two identical names, gross binding, vol slack, no costs, `tie_break = 1e-6`: an equal split within 1e-3.
- [ ] (e) **Dead band,** diagonal model: `|μ_i| < κ_i·c` with `w0_i = 0` stays exactly 0. (e′) Correlated model, cap binding: `|μ_i − 2λ_eff(Σw)_i| ≤ κ_i·c + 1e-7` for every name left at `w0_i`, and a μ = 0 name does trade as a hedge.
- [ ] (f) **Borrow** charges shorts only: a long-only problem does not change with the rate (1e-6); a name with `−b < μ_i < 0` and no costs is not shorted (exactly 0).
- [ ] (g) **Scaling:** Σ × 4 (F and specific) gives weights × 1/2, to 1e-6 (R18.1).
- [ ] (h) **Solver chain,** patching `_run_solver`: a `solver_error`, a non-optimal status, a book that fails the post-check, and a false `infeasible` each fall through to SCS, log `optimizer.solver_failed` and appear in the attempts; all failing returns a failure marker, no exception.
- [ ] (i) **SCS alone and OSQP alone** solve (b) and (c): post-check passed; SCS objective within 1e-6 of Clarabel's; OSQP's σ in `[(1 − vol_tolerance)·cap, cap]` when the cap binds.
- [ ] (j) **Pins:** pinned names come back as exactly `0.0`; `turnover_offset` counts their closing trades; `w0_i` and exact-box values are returned exactly, not approximately.
- [ ] (k) **Determinism:** two calls are bit-identical.
- [ ] (l) **Bad inputs** raise before any solve (`_run_solver` patched to fail the test if called): neither or both of cap and `risk_aversion`; NaN μ, costs or `w0`; a negative cost.

**End of P1:** push, CI, report. Include the Clarabel fallback count seen in the tests, if any.

---

## Part P2 — constraint families, two levels, vol targeting

### Task 6d — the review of Task 6: decisions and fixes (part 7)

Review: workflow `wf_188fa266-391` (three reviewers, then one agent that tried to refute every finding; none missing). Results: `artifacts/step-reviews/task-6/`. The maths of `solve_mvo` held: 150 random pod problems with pins matched an independent model within 8.7e-10 in objective, with no breach. Decision 13 stands. Decisions per finding:

**Code, each test-first (red, then green):**
1. **OSQP (M1 = C1, major; replaces decision 8).** At 60 names and more OSQP usually hits its iteration limit at λ = 0, so today the last solver works only for small pods (it fails safe). New rule:
   - Probe λ = 0 with its own iteration bound, a module constant of 20,000. `optimal` with σ ≤ `cap_used`: the answer, `λ_eff = 0`, as now. `optimal` with σ above it: bracket and bisect, as now.
   - Probe ends `user_limit` or `optimal_inaccurate`: go on to the bracket from λ = 1. Any other status ends the attempt, as now.
   - After such a failed probe only, also accept a book with σ below the floor when `λ·(cap_used² − σ²) ≤ _SLACK_GAP` (2e-5 a year), with `λ_eff = 0`. By weak duality that number bounds how far the book's objective is from the optimum. The bracket fix alone solved 10 of 30 slack-cap cases; with this stop it was 30 of 30.
   - Tests, OSQP alone, with costs, borrow and the production tie-break: 60 and 120 names with the vol cap binding, and with gross binding and the vol cap slack. Compare the objective with Clarabel's: within what `vol_tolerance` allows when vol binds, within `_SLACK_GAP` when it does not.
   - **Amended (part 9, after CI):** on Linux OSQP ends `user_limit` on both slack fixtures that it solves on the Mac (CI red on `64e1b5e` and `34e49ad`). Whether OSQP converges on a hard slack pod depends on the platform, and this rule never promised it, so no test may assert it. The slack tests become:
     - (i) *Stop rule:* a small slack pod with gross binding, real OSQP, only the probe's status forced to `user_limit`. It must return a book with `λ_eff = 0`, within `_SLACK_GAP` of Clarabel's objective, stopping at the first `λ` that meets the certificate. Every bracket solve must need under 20,000 iterations (a tenth of the limit), so the platform cannot flip it.
     - (ii) *Fail-safe:* the same pod, with `user_limit` also forced before the certificate is met: no book, `optimizer.solver_failed` logged. It replaces the seed-1 test.
     - (iii) *Large slack pods, 60 and 120 names, real OSQP:* either a certified book as in (i) that passes the post-check, or `user_limit` with no book and the failure logged. Anything else fails.
     - Item 1's four faults must each be killed by (i) or (ii), not by (iii) alone. The vol-binding large tests stay as they are: they pass on both platforms.
   - The same holds for every later test that runs OSQP alone (Tasks 7, 8, 12, 13): assert a solved book only on a problem that converges with that margin.
   - Trade-off for `worklog.md` (Rule 8.5): the third solver may return a book up to 0.2 bp of NAV a year below the optimum, instead of no book.
2. **Dual (C2).** In the cap form a vol dual that is `None` or not finite is a failed attempt (status `no_dual`), so the next solver is tried.
3. **Exceptions (C3).** `_run_solver` catches `cp.error.SolverError`, `ValueError`, `ArithmeticError` and OSQP's own exception type, by name, and returns `solver_error`. Never `except Exception`: a `DCPError` or a `TypeError` must still raise.
4. **Log (C4).** `optimizer.solver_failed` gains `error` (the exception's text) and `breach_detail` (limit, value and threshold of each breach). `breaches` stays the list of names.
5. **Empty solver list (C7).** `_solve_chain` raises `ValueError`.
6. **−0.0 (C8).** `_clean` returns `x + 0.0`.
7. **Docstrings only:** `λ_eff` is not reliable at vol caps of about 1e-3 and below (M5); a `vol_tolerance` near 1e-7 always ends in `bisection_limit` on OSQP, which fails safe.

**Tests only (the code is right; injected faults survive):** adopt the cases of `artifacts/step-reviews/task-6/test_extra.py`, in the style of the existing files. Order: T1, T2, then T3–T9, T11, T12.
- T1 (`x01`–`x03`): pins with distinct `mu` and costs against a set built on the remaining names; `mu` and costs in shuffled order with an extra name.
- T2 (`x04`): one diagonal closed form for the three solvers, with a buy, a short, short more, cover, sell part, buy more.
- T3 (`x12`, `x13`), T4 (`x07`–`x10`, `x25`), T6 (`x23`), T7 (`x05`, `x06`), T8 (`x18`: 5% long, 3% short), T9 (`x14`–`x17`), T11 (`x20`–`x22`), T12 (`x11`, `x19`, plus an unknown pinned name).
- T5: `oracle_for` gets the pod's sides, `max_weight`, `shrink_only`, boxes and the real market, with one negative test per kind.
- One more: a clip box widened by 1 in `solve_mvo` must fail a test.
- Proof: in a throwaway copy under `$TMPDIR`, re-inject the surviving faults these cases name and show that each is now killed.

**Carried to later tasks:**
- Task 7: the `single_long`, `single_short` and `adv` binding tests also run for SCS alone and OSQP alone (T10).
- Task 8: bind pod and level with structlog's `bound_contextvars` (C5 is no defect); in OSQP's level-2 form, when `s` meets everything except vol, scale `s` to `t_eff` and skip the QP (C6); pin `_TIE_BREAK` with a test; one solver falling back is not an owner alert (M4).
- Task 10: when no conic solver is configured, the kept book's alert says so (C7).
- Task 12: Clarabel ended `optimal_inaccurate` in 0 of 1,710 solves on the test-world models and 7 of 600 on another generator, all solved by SCS (M4). Judge the 1% rule with that in mind.

**Done:** both test files green, lint, format and mypy clean, records written, then the end of P1: push and CI.

### Task 7 — Every family binds (brief task 2; R10; T:M9, N8, C10, C17)
- [ ] One test parametrised over `(family, constructor)` with ids: `gross`, `net_min`, `net_max`, `beta_min`, `beta_max`, `single_long`, `single_short`, `sector` (both signs), `style` (both signs), `adv` (both signs, part 5), `adv_unusable`, `not_shortable`, `unknown_shortable`, `turnover`, `vol`. For each:
  - **counterfactual:** the same problem without this family only (`vol` keeps a finite gross) breaches it, by the oracle;
  - with it, the book sits within `_BIND_TOL` of the true limit;
  - `active_constraints` names it (not for shortability and the shrink-only box, which must hold exactly);
  - the oracle finds no other breach.
  - (part 5) the `gross`, `vol` and `turnover` books hold longs **and** shorts, so that gross differs from net.
- [ ] (part 6) `solve_mvo` on a fund-level set with a pinned held name: its closing trade uses up part of `max_turnover`, `turnover` binds, and the oracle finds no breach. Dropping a soft family drops nothing else (fault #51 of Task 5b, still alive).
- [ ] (part 5) `soft_expressions` (R15) is the only definition of turnover and the styles on the cvxpy side, and it equals the numpy side on random books to 1e-12.
- [ ] Only momentum needs cutting while value is at its cap: both hold, and each style has its own entry.
- [ ] A sector SPDR and the stocks of its sector share one cap; SPY is in no sector.

### Task 8 — Two levels and netting (brief task 3; R6, R7, R9, R11; T:M6–M8, N3, N15, N20, S:M1–M5, S:m1–m4, S:m8, S:m12, C1, C11, C18)
- [ ] (part 5) `view_pod`, `weight_pod` and `held_pod` in `opt_world.py`, with `PodInput`.
- [ ] (part 6) `optimizer.solver_failed` carries which level and which pod it came from (R5): Task 6 logs only `problem`, because `solve_mvo` knows neither. Not under the key `level`, which structlog overwrites. A test reads both fields from the log.
- [ ] **Level 1:** a view pod sits at `σ_p`; `mandate.max_gross`, `max_weight` and the side flags bind; a weight pod scales down only (vol and gross), never up; a held pod with slack caps comes back unchanged, exactly; a held pod above its budget only shrinks; budget 0 closes without a solve; a pod whose solvers all fail keeps its book exactly and the others go on; two pods share no variable (changing pod A leaves pod B's book bit-identical).
- [ ] **Hedge view:** when gross binds before vol, a zero-alpha hedge gets no weight. Assert it, and document it (R2).
- [ ] **Level 2, closed forms:** only vol binds → `w = s·t·(1 − 1e-6)/σ(s)` to 1e-6. Only the beta cap binds, box slack → `w = s − Σ⁻¹a·(aᵀs − b′)/(aᵀΣ⁻¹a)` with `b′ = b − 1e-6`, to 1e-5.
- [ ] **Level 2, oracle:** 3 names plus an unheld SPY, vol slack. Enumerate every active set of at most 3 linear constraints (box, net, beta, sector, gross at the tightened limits), solve each equality QP in numpy, take the best feasible point: `‖w − oracle‖∞ ≤ 1e-5`. The Euclidean projection gives a different book with a higher tracking error.
- [ ] **Shrink-only:** no new name, no flip, `|w_i| ≤ |s_i|` exactly; a feasible `s` returns `w == s` exactly with `solver is None`.
- [ ] **Attribution:** pods +0.04, +0.02 and −0.01 with `w = 0.03` give +0.0266667, +0.0133333 and −0.01. `s_i = 0` changes nobody. `pod_targets` sum to `w` (1e-12) and never exceed the level-1 books.
- [ ] Pod A exits X while pod B holds X: the fund keeps B's X.
- [ ] All books empty: `OPTIMAL`, empty target, `target_vol = 0`, `solver is None`. Offsetting pods with `σ(s)` near 0 give finite numbers.
- [ ] **`optimize` input checks (R11):** each bad input raises its named error before any solve. The model's age: 30 sessions pass, 31 raise. A model dated `as_of` raises `LookAheadError`. Duplicate pods, budgets above 1, NAV ≤ 0, NaN μ, a horizon below 1.

### Task 8b — the review of Tasks 7 and 8: decisions and fixes (part 10)
Workflow `wf_be8ad680-d75`: three reviewers and a verifier on `8b7f463`. 30 findings, all reproduced, none refuted. The full text (`artifacts/task-8b/review.json`, copied by the executor) holds the numbers, the repros and the verifier's comment on each fix. **Where a finding and this list differ, this list wins.** No wrong book was found against the plan as written: every non-empty `OPTIMAL` book of 400 random worlds passed the oracle. The worst finding, S1, is a defect of R8 and R9 and is Task 8c.

**Code** (test first, one commit or a few):
- [ ] **S2 (shortability).** R10 as amended: False covers, unknown is shrink-only. At both levels a held or wanted name forced to 0 by shortability, or by a mandate side, is recorded in `closed` (`not_shortable`, `mandate_side`) with an alert that names it; an unknown name that touches a held or wanted short raises an alert. The oracle's rule changes in the same way; `test_an_unusable_adv_does_not_widen_the_other_bounds` changes because the rule did (Rule 1.6, say so in the worklog).
- [ ] **M3 (S11).** A scaled weight pod lists `pod_vol:<pod>` or `pod_gross:<pod>`, whichever ratio set the scale (both on a tie within `_BIND_TOL`).
- [ ] **S3.** Per pod, an alert names every unmodelled name that is held or wanted, with its weight. `_check_inputs` refuses a symbol with `normalize_symbol(s) != s` (`ValueError`) in `book`, `weights`, `mu`, `closed`, `shrink_only` and `horizon_days`. No coverage floor (Backlog).
- [ ] **S4.** Closings that were refused are named, by pod and reason, only for names the pod really holds: in the `KEPT_BOOK` alert. (A pod whose solvers all failed applies its closings after Task 8c, so it refuses none.) "Exits" is reason `exit`; the rest are "closings".
- [ ] **S6.** A weight pod's held name that its weights leave out is `not_proposed`. `closed` counts only names with a non-zero weight in that pod's book; a name that was wanted and never held goes to S3's alert, and `test_l1_a_weight_pod_drops_unmodelled_targets` changes accordingly. Contract docstring: `closed` is per pod, and the fund may still hold a listed name through another pod.
- [ ] **S7.** For `KEPT_BOOK`: `pod_risk_aversion` is 0; the alert gives the kept book's vol against `fund_target_vol` when it is above it, or "unknown" with the unmodelled names; the docstring says that `pod_status` and the vol targets describe what was asked, not the kept book.
- [ ] **S9.** A budget at or below `_BUDGET_TOL` is a zero budget. Blank pod names, blank close reasons and a model without `fund.benchmark` (when any pod has a book, a view or a weight) raise before any solve.
- [ ] **S10.** `_attribute` skips only `s == 0.0` or `w == s`, so the targets sum to the fund book within 1e-12; regression test with a gap below `_ZERO_TOL`.
- [ ] **S12.** Docstring: `pod_vols` belongs to `pod_books`, not to `pod_targets`.
- [ ] **M4 (OSQP's scaling at level 2).** R5's method stays, and a level-2 book that came from it raises an alert that calls it an approximation. Trade-off (Rule 8.5): bisection would cut the worst tracking-error gap from 14% to 1.5% and the needless `KEPT_BOOK`s from 81 to 1 of 116, but it is reached only when Clarabel **and** SCS fail, which happened in 0 of about 2,300 measured solves; both of today's outcomes are safe. Backlog row with these numbers.

**Tests** (the injected faults that survived must now be killed):
- [ ] T-1, T-3 to T-9, T-11, T-12 and S13 (except its `t_eff` part), as the findings and the verifier's comments say. T-1 is the most important: `optimize` itself is shown to enforce **every** family of R10 at level 2, and turnover for names that stay, one case per family with its counterfactual.
- [ ] T-10: patch Clarabel to fail at level 2 only, or assert the whole `solver_attempts` tuple with an iteration margin.

**Records:** correct the worklog's line under Task 8 that a build from cash above `max_turnover` keeps the book. It is false: with `w0 = 0` the result is a partial build, `OPTIMAL`, turnover 0.999999, `turnover` binding. Add the correction as a new entry and leave the old line. Decisions-log row: R10's shortability rule. Backlog rows: model-coverage floor (S3), the vol of `pod_targets` as a report field (S12), OSQP bisection at level 2 (M4).

**Answered, no change:** safety (c), `KEPT_BOOK` leaves a pod with an unmodelled name out of `pod_vols`; safety (d), in a view pod a held name without `mu` is shrink-only. M1 and S5 are Task 10 (k).

**Done:** the portfolio tests, lint, format and mypy clean, the fault proof, one push, CI green.

### Task 8c — the fund's vol cap and pods between proposals (part 10; S1, S8, M2, T-2)
Two facts from the review. `σ(w) ≤ t_eff` cut two quiet correlated books on every call (gross 0.20 → 0.01 in ten calls, vol 3% against a 10% target). And with any fund limit binding, a held pod restarted from its netted target while a trading pod asked for its full size again, so it faded (0.10 → 0.004 in 11 calls). Four of the five pods rebalance weekly or on events: this would have been the normal day.

**Decided** after workflow `wf_aef0791a-c5d` (a many-day simulation of five designs, a map of the callers, an attack on the winner; `artifacts/task-8c/design.json`, copied by the executor): the cap is `t`; a pod that is not due asks for its last level-1 book (`STANDING`); a failed pod's book is scaled into its own caps. R6–R10, R13 and R15 are amended above. The reason is **stability and fairness, not turnover**: the same request gives the same book every day and all pods share a cut. Turnover fell in most simulated worlds and rose by up to 19% in some. Rejected: only raising the cap (the held pod still pays the whole excess), protecting held books at level 2 (departs from the brief's netting objective), re-sending the last proposal (trades yesterday's stat-arb weights).

**Costs accepted:** a quiet pod may buy back room that other pods free, never above its last request; after a one-day cut of the scalar or its budget it stays small until its next proposal; an order that did not fill at all waits for the next proposal (Task 14's removed-name rule).

- [ ] `optimize` and level 1 as R6, R7, R8 and R10 now say; no new `PodInput` field: `STANDING` is an input status that needs `weights` and shares the weight pod's branch. `proposal_as_of` carries the request's date, so a future one raises `LookAheadError`.
- [ ] **S1:** two correlated standing pods, shipped limits, ten calls: targets equal the books exactly, `solver is None`, `vol` not binding.
- [ ] **Only vol binds:** two pods with the same ± book at `√0.5·t`: share `(1 − M)/√2`, vol `t(1 − M)`.
- [ ] **`net_max` 0.30,** 5 names at 0.04 standing and 5 at 0.05 trading (diagonal model): 0.0249999 and 0.0349999 on each of ten calls.
- [ ] **Fixed point,** one case per fund limit (net_max, net_min, beta, sector, style, gross, vol): repeating the call moves no pod target by more than 1e-5.
- [ ] **`KEPT_BOOK` on the day a pod says `FLAT`:** `pod_books[h] == {}`, `pod_targets[h]` the old book; on the next quiet day h goes to 0. The same with one exit.
- [ ] **`shrink_only`:** request 0.02, held 0.05 gives 0.02; exited but held gives 0; a weight pod asking 0.05, held 0.01, gives 0.01.
- [ ] **Silent pod** (`HELD_NO_PROPOSAL`): another pod frees room, it buys nothing, and there is an alert.
- [ ] **Scalar 1 → 0.25:** `pod_books` = 0.25 × the request, status `STANDING`; a gross case; a slack case that is exact.
- [ ] **Turnover cap 0.30 from cash,** requests 0.20 and 0.25: 0.125 and 0.175 on the first call, 0.20 and 0.25 on the second.
- [ ] **Uncovered held name:** closed as `not_proposed`, alert. **Mandate:** a request above `max_weight` is clipped; a short is 0 where shorts are barred.
- [ ] **Failed pod above its budget** ends at `σ_p`, the healthy pod keeps its own budget; inside its budget its book is exact; its exits are applied. **T-2:** two view pods with budgets 0.6 and 0.2 sit at `√b_p·t`.
- [ ] The existing tests that pinned `t_eff` or `target_vol` change because the rule did; list them in the worklog (Rule 1.6).

**Records:** Decisions-log rows for R8 (cap `t`; replaces the row that says the fund cap is `t_eff`), R6 (`STANDING`, and why `max_weight_proposal_age_sessions: 0` still stands: it stops an old proposal being traded as a new one, while a standing request is the caller's statement that the pod was not due), R7 and R10. Fault proof, one push, CI.

**Hand-off obligations** (into the stage's hand-off note at Task 17): 43, quiet pods have no `mu`, and a cut made after the optimiser that will not apply itself again tomorrow (Kelly, hurdle, later 47–49) must lower the request by the same ratio, or it is bought back; Stage 44's RESIZE must **not** be fed back, or the fading returns; 45, stops go into `closed` once; 50 and 52, unfilled orders, marks and renamed symbols; 49 and 55, only the caller knows who was due; 56, keep the last report with its proposal dates.

### Task 8d — the review of Tasks 8b, 8c and 9: decisions and fixes (part 10)
Workflow `wf_45f3aa30-021`: two reviewers and a verifier on `31372a5`; 18 findings confirmed, 1 refuted (P-11). No wrong book: 300 random worlds, no breach by the oracle. Full text: `artifacts/task-8d/review.json` (copied by the executor). Where a finding and this list differ, this list wins.

**Code**, test first:
- [ ] **B2 (P-4, P-5): shortability notes come from what the pods ask,** not from the fund's net book. One alert per pod and cause that lists the names, and says covered, not opened, or kept because unknown. `not_shortable` goes into `closed` when a pod held the short, its level-1 book is still short and its `pod_targets` weight is 0. No alert for a pod that covers by itself. The word match behind `noted` goes. Pods of every status count when the flag is unknown.
- [ ] **B3 (P-12):** after the shrink-only clip, a held name that ends at 0 is `not_proposed`, for `WEIGHTS` and `STANDING`, also in the `KEPT_BOOK` alert.
- [ ] **B4 (P-6):** the silent-pod alert is raised whenever the pod holds something and its budget is above `_BUDGET_TOL`, whatever the builder says. Text: "no usable request today: the pod only holds". The test that pinned the hiding changes.
- [ ] **B5:** `proposal_as_of` None raises `ValueError` before any solve for `OPTIMIZED`, `WEIGHTS`, `STANDING` and `FLAT`.
- [ ] **B6:** a shrink-only held short has `mu = −borrow`, so the borrow fee never argues for covering it (held pods and view pods alike). Test at a half spread of 1 bp: the held book comes back unchanged.
- [ ] **B7:** a failed pod scaled into its caps lists `pod_vol:<pod>` or `pod_gross:<pod>`.
- [ ] **`vol_shortfall`** names the fund limits that bind, or says that none does.
- [ ] **B1:** docstring of `OptimizerReport.pod_books`: for `HELD_*` and `KEPT_SOLVER_FAILED` it is what the pod holds, not a request.

**Tests** (each kills the faults named in the finding): P-1 (the fund cap at scalars 1, 0.5 and 0.25 with two pods, budgets that sum to 0.6, the shortfall and the `KEPT_BOOK` alert at a lower scalar), P-3, P-7, P-8, P-9, P-10, P-13, and the three survivors the verifier added: P55 (pods' vols between `(1 − tolerance)·t` and `t`), P14, P05.

**Records:** Decisions-log row for B1. Hand-off obligation for 55: after `KEPT_SOLVER_FAILED`, send the same proposal again.

### Task 9 — Vol targeting accuracy (brief task 4; R8; T:m9, N5)
- [ ] One pod with budget 1, 50 names, scalar 1, 0.5 and 0.25: `|σ/t − 1| ≤ 0.005` for t = 10%, 5% and 2.5%; also assert ≤ 1e-5, which is what the method should give.
- [ ] Two pods with equal budgets. Same views: level 2 scales to `t`, `vol` binds. Uncorrelated: `σ(s) = t` within 1e-5. Opposite: `σ < t`, and a `vol_shortfall` alert carries both numbers.
- [ ] One of two pods idle: `σ = t·√0.5`, no alert, `vol` not binding. A mixed day (one view pod at its cap, one weight pod at half its budget, uncorrelated): σ equals the hand value, no alert.
- [ ] A pod whose gross binds first: `σ < t`, `pod_gross:<pod>` is binding, `vol` is not, nothing is scaled up.
- (part 10) The item "many names near 0.25% with dust on" moved to Task 11: level-1 dust does not exist before it, so a test here would prove nothing.

**End of P2:** full suite, push, CI, report.

---

## Part P3 — relaxation, dust, random problems, timing

### Task 10 — Infeasibility and the relaxation order (brief task 5; R10; T:B2, T:M5, T:m4, N7–N9)
`loose_limits()` plus the limits named. `M` = 1e-6. "≈ x" means `relaxed_to ∈ [x, x + 1e-5]`.
- [ ] (a) **Turnover only.** One held pod (`mandate.max_gross` 4), 120 names, gross 2.5; `max_gross` 2.0, `max_turnover` 0.1. `RELAXED`, one entry: `turnover` ≈ 0.5. Gross ≤ 2.0. The same on 20 seeds.
- [ ] (b) **Style only.** A long-only weight pod of gross 0.6, momentum z = 1 for every name, `w0 = 0`; `net_min` 0.3, style cap 0.1, `max_turnover` 1.0. One entry: `style:momentum` ≈ 0.3. Turnover is not listed.
- [ ] (c) **Both.** (b) with `max_turnover` 0.1: `style:momentum` ≈ 0.3 and `turnover` ≈ 0.3.
- [ ] (d) **The order decides.** One held long-only pod, net 0.9, z = 1; style cap 0.5, `max_turnover` 0.1. With `[turnover, style]` only `turnover` is relaxed, ≈ 0.4. With `[style, turnover]` only `style:momentum` is relaxed, ≈ 0.8.
- [ ] (e) **One slack per style:** momentum must be relaxed, value need not: value ends within its own cap and is not listed.
- [ ] (f) **Barely infeasible:** a turnover cap 5e-8 below the minimum is recorded; one 1e-3 above it is not.
- [ ] (g) **Hard-infeasible:** `net_max` = −0.05 and every name unshortable. `KEPT_BOOK`; the target equals `w0` exactly; `pod_targets =` the current books, `pod_books` the level-1 ones; an alert; the error log `optimizer.kept_book`; pending exits named in the alert and not applied.
- [ ] (h) (a) with `relaxation_order: []`, and with `[style]`, gives `KEPT_BOOK`.
- [ ] (i) Every solver failing in phase 1 gives `KEPT_BOOK`; in the main solve it gives the phase-1 book (part 10, Task 11b). OSQP is never called for a phase-1 problem.
- [ ] (l) (part 10; `step-reviews/task-6/chain-REPORT.md` §5) **`_meets` with slacks.** A phase-1 problem has the weights and the slacks as variables, and `_meets` sets one variable only, so a point would be judged with unset or left-over slacks. It takes a mapping of variable to value, and every variable of the problem must be in it (else `ValueError`). Tests: a feasible point with its own slacks is accepted; the same point with a slack too small is refused; left-over slacks of an earlier solve change nothing; a missing variable raises.
- [ ] (j) No infeasible problem raises. Hard limits hold at their true values in every `RELAXED` book, by the oracle.
- [ ] (k) **Closing everything (part 10; M1, S5; amends R9's "All books empty: no solve, `OPTIMAL`").** The empty book is checked like any other. It passes: `OPTIMAL`, no solve, no `vol` in `binding_constraints`. Only turnover is breached: `RELAXED`, `turnover` recorded at `Σ|w0| + 2M`, no solver call (the slack is a constant). A hard band without 0 (`net_min > 0`, `net_max < 0`): `KEPT_BOOK`. The same three results when every name is pinned (`if not free.symbols` in `_net`), when two pods offset exactly, and for `FLAT`, `ZERO_BUDGET` and `WEIGHTS {}`. A 1 bp leftover gives the same status as none. With `relaxation_order: []` a close-out above the cap is `KEPT_BOOK`; `docs/optimizer.md` says so.

### Task 11 — Dust (R7, R9; T:M7, N5, N17, S:M7)
- [ ] A view pod's sub-0.25% names go to exactly 0 and the pod still sits at its vol cap. A held name trimmed below 0.25% is sold out.
- [ ] A name with `|s_i| < min_position` is dropped without a solve; if the rest passes, `solver is None`.
- [ ] Netting creates dust (+0.40% and −0.20%): dropped at level 2, listed in `dust`.
- [ ] No weight in any target has `0 < |w| < min_position`, except names in `dust_kept`. `min_position = 0` turns the rule off, and then no weight is below 1e-9.
- [ ] A dust re-solve that fails keeps the last accepted book, fills `dust_kept`, alerts, and is not `KEPT_BOOK`.
- [ ] **Sleeves, stated in advance:** a pairs pod with ±0.40% legs scaled to 0.6 (±0.24%) loses every leg: `dust_gross` equals its level-1 gross, and an alert fires. An event pod with ten names at 0.50% scaled to 0.9 (0.45%) loses nothing.
- [ ] The loop ends within the number of names.
- [ ] (from Task 9; T:m9, N5) Vol accuracy with dust on: a view pod with many names near 0.25%, some of which are really dropped (assert it), still ends with `|σ/t − 1| ≤ 0.005`, because dust is re-solved inside level 1. The counterfactual, the same names dropped after level 1 without a re-solve, misses 0.005.

### Task 11b — the review of Tasks 10 and 11: decisions and fixes (part 10)
Workflow `wf_e73f1dc0-162` (its first run was lost to a network failure): two reviewers and a verifier on `e677558`; 19 findings, all confirmed. No hard limit ever moved, and the relaxations equal an independent linear-programme reference for every order. Full text: `artifacts/task-11b/review.json` (copied by the executor). Where a finding and this list differ, this list wins.

**Code,** test first, in this order:
- [ ] **P-1 (crash):** a false "infeasible" in the second stage of phase 1 raises from comparing cvxpy variables. Test `worst is None` instead. One test per order.
- [ ] **B-3, and P-5 with it:** slacks from the inward limit, no retry (R10 as amended). The test that forced the retry goes with the rule. Style cap `0.3 + 1e-6` to `0.3 + 1.9e-6` and turnover cap `0.5000011` to `0.5000019` are `RELAXED` or `OPTIMAL`, with only the culprit listed.
- [ ] **P-7:** skip phase 1's second stage when the largest slack is at most `_ZERO_TOL`. When a style really needs a slack, SCS alone does not finish: `KEPT_BOOK`, written down in `docs/optimizer.md` and the Backlog.
- [ ] **B-2:** the phase-1 book as the answer when the main solve does not finish (R10 as amended). Regression worlds: seeds 88, 1045 and 1445 of `seeded_world`, seed 333 of the Task 10 sweep. Widening the margin is rejected: some worlds solve at one width and fail at a larger one. `test_t10i_a_solver_failure_anywhere_keeps_the_book[main]` changes because the rule did.
- [ ] **P-2:** OSQP's shortcut (scale the sum, no solve) only when nothing with a non-zero request was pinned; otherwise the QP, the scaling and the "approximation" alert. A test with a pinned wanted short; `test_t11_osqp_scales_the_book_without_the_dust` now solves, so assert its iteration margin.
- [ ] **B-4, B-5:** R9 as amended.
- [ ] **B-6:** the level-1 alert keeps the words "dust kept" and says it is the pod's request, and that the fund drops the names that stay below the minimum.
- [ ] **B-7:** `dust_gross` is measured from the book the netting had when it pinned the name (its share by `_attribute`, less the final share), so that dust is not blamed for what an ADV cap took.

**No change: B-1 (flicker).** With price drift, names asked for at 0.28–0.39% can be bought, sold and bought again: 0.55% of NAV a day against 0.28% without the dust rule in a synthetic quiet market, about 3.5 bp of NAV a year at the 5 bp half spread. A lower exit level would halve it, but it leaves positions below 0.25%, which the brief rules out, and adds a tuned parameter. `docs/optimizer.md` states the cost; Backlog row for Stage 56, which measures turnover on real data.

**Tests,** after the code: P-3 (several dust passes, a pass that ends infeasible), P-4 (two styles that need different slacks), P-6 (phase 1 honours every hard family, one case each; and in Task 12's property each `KEPT_BOOK` is shown to be unavoidable by an independent linear programme over the hard linear limits), P-8, P-9, P-10, P-11. The 25 faults that the verifier lists as still alive with Task 12's tests must be killed or explained.

**Records:** P-12 (Task 10's fault table and test count, as a correction), the worklog entry, Decisions-log rows for R9 and R10, the Backlog rows for B-1 and P-7.

### Task 12 — Acceptance: random problems (the brief's criterion; T:M4, T:M6, S:M6, N16, C:M5)
Hypothesis draws a seed and structural choices; numpy builds the arrays, valid by construction.
- **World:** 5–40 stocks, SPY, 0–3 sector SPDRs, 2–4 sectors, 2–3 styles; some unusable ADV; some names not shortable or unknown.
- **Pods:** 1–3 view, 0–2 weight, 0–2 held; some with budget 0, empty books, exits, unmodelled names. Budgets sum to ≤ 1; scalar in [0.25, 1].
- **Limits:** drawn around the shipped values, `net_max = net_min + width`; books sometimes breach them; sometimes `net_min > 0` or `net_max < 0`.
- [ ] **`test_property_every_constraint_is_honoured`:** `optimize` never raises, and:
  - `OPTIMAL` or `RELAXED`: **the oracle** finds no breach at the true limits, or at `relaxed_to` for the relaxed families (1e-9), and `check_constraints` agrees with it; `σ ≤ t·(1 + 1e-9)`; the box, the dust rule and `Σ pod_targets = weights` hold;
  - `OPTIMIZED` pods meet their gross and `σ_p`; weight pods equal `c·target_weights` with one `c ∈ [0, 1]`; held pods never grow; `STANDING` pods equal `c ×` their clipped request; repeating a call moves no pod target by more than 1e-5 unless turnover binds;
  - the report's vol, beta, gross, net and turnover equal the oracle's (1e-9);
  - `KEPT_BOOK`: the target is `w0` and there is an alert.
- [ ] **It must fail for a lazy optimiser:** whenever `net_min ≤ 0 ≤ net_max` and `beta_min ≤ 0 ≤ beta_max`, `w = 0` meets every hard limit, so the status is **not** `KEPT_BOOK`; if `s` passes every check, `w == s`; a view pod with slack name and gross caps sits at `σ_p` within 1e-5. Record `hypothesis.event(status)`.
- [ ] **`test_random_problems_are_mostly_solved`** (seeded, 60 worlds, no hypothesis): at least 60% `OPTIMAL` or `RELAXED`, and at least 80% of those have a non-empty book. Replace `optimize` by one that returns 0, then by one that returns `KEPT_BOOK`: both must fail this test or the property (do it once by hand; record it in the worklog).
- [ ] Settings: `derandomize=True, deadline=None, max_examples=150`, `too_slow` suppressed. If it takes more than about 60 s, or Clarabel falls back in more than 1% of the solves, ask.

### Task 13 — Performance (brief task 6; T:m6, N11)
- [ ] `world500`: 500 stocks, SPY, 11 SPDRs, 20 factors; view pods of 300, 100 and 12 names, a weight pod of 120 names in pairs (some legs below 0.25%), a weight pod of 40; some names overlap, and **together the pods ask for all 500 stocks (assert it)**; a book of gross about 1.5. (Part 10: the pods were 200, 60 and 12, which with the weight pods is 432 names at most, so the brief's "500 names" was never solved.)
- [ ] (part 10) **One solve with 500 variables:** `solve_mvo` on a fund-level set of the 500 stocks with every family of R10, < 3.0 s, also marked `timing` and listed. Needed because dust leaves level 2 of `world500` with fewer variables; record how many it has.
- [ ] `test_optimize_500_names_under_3s` (`@pytest.mark.timing`, a module-level `def`, listed in `test_toolchain.py::TIMING_TESTS`): one warm-up call on **different** data, then one full `optimize` < 3.0 s. It checks that `report.dust` is not empty and that the `_run_solver` spy counted more calls than view pods + 1.
- [ ] The same budget for a turnover-infeasible book: `RELAXED` and < 3.0 s.
- [ ] SCS alone on `world500`: post-check passed. Record its time; if it is above 3 s or not `optimal`, ask.
- [ ] Record the cold-call time.
- [ ] (part 5) **OSQP alone on `world500`,** both levels: a reviewer saw it stop at its iteration limit after 22–25 s on 512 names. Record status and time. If one failing OSQP solve costs more than 3 s, report the iteration count that bounds it and ask. Never a wall-clock limit: reruns must be bit-identical.
- [ ] (part 5) Record the time of `build_constraint_set`; `_sectors` took 0.07 s of 0.11 s, and a pod-level set does not need it.

**End of P3:** the part's tests, push, CI, report.

---

## Part P4 — builders, package API, docs, smoke run

### Task 14 — Builders, API, docs (R6, R11, R15; T:m2, S:M1–M3, S:m3, S:m5, S:m9, C2, C4, C7–C9, C11, C18)
- [ ] `pod_posteriors` equals `expected_returns` called with that pod's proposal alone; weight pods and pods without a proposal have none.
- [ ] `pod_inputs`: **one test per row of both R6 tables**, each asserting status, reason, box and alert. Every drop reason is tested with and without another placed view. Ages: `max_weight_proposal_age_sessions` 0 accepts the same day and holds the day before; a proposal or book dated tomorrow raises `LookAheadError`. Budgets come from the config or the override.
- [ ] The shared ADV-coverage helper in `quant/metrics/liquidity.py`; `liquidity_from_view` keeps its results (its tests stay unchanged). `market_inputs` with a fake `DataView`: coverage just below and at the minimum; ADV 0; a blocked symbol; (part 10, P-2) a `DataError` on shortability means **unknown**, so a held short stays and does not grow (test it through `market_inputs` and `optimize`); reindexed to `symbols`; (part 5) `shortable` holds real booleans for the known names, because a text such as "N" would read as shortable, and NaN for the unknown ones, never False.
- [ ] `atlas.portfolio` exports: `STAGE_42_OPTIMIZER`, `STAGE_42_CONSTRAINTS`, `STAGE_42_VOL_TARGET` in `test_public_api`. Every public callable has a docstring with units; each module docstring has `**Units.**` and `**The maths**`.
- [ ] **`standing_request` and `pod_inputs(standing=…)` (part 10).** `W = report.pod_books[pod]` of the last run, whatever its status. A name with a non-zero `pod_targets` weight that the pod no longer holds leaves the request (stopped, rejected or never filled); a name the netting cut to 0 stays. `marks` = price now / price then × NAV then / NAV now, both prices read today from one split-adjusted series; a name without a mark keeps its weight and goes into `shrink_only` with an alert. Tests: one per new R6 row; 10 sessions stand and 11 give `HELD_NO_PROPOSAL`; `proposed_on` tomorrow raises; an expired horizon closes the name as `expired`; removed, cut-to-0 and partly filled names; a 1:10 reverse split leaves the request unchanged; a missing mark never grows a name.
- [ ] **`docs/optimizer.md`:** (part 10: also the standing request, and that the turnover cap delays a build and does not limit it) the objective and λ, the two levels, budgets and the fund cap `t`, the R6 tables, families and relaxation, what `KEPT_BOOK` does, the alerts, the config keys, and the limits: ±0.5% is **in-model** accuracy; the model has under-predicted risk by 6–10% on average (bias 1.856 in 2020); snapshots are month-end; the turnover cap is per call; dust can break pairs; a hedge view gets no weight when gross binds first. `test_optimizer_docs.py` pins the headings and the in-model sentence.
- [ ] `docs/black-litterman.md`: edit only inside its existing sections; keep the 13 headings and the 11 names; never write "without spillover from the other pods"; add the pointer to `optimizer.md` and its test.

### Task 15 — Real-lake smoke run (read-only, in-sample; T:m7, S:M10, S:m5, S:m10, C12)
- **Setup:** `artifacts/smoke_run.py`, outputs in `artifacts/smoke/`. The main lake (`ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`) is only read; record file counts and sizes before and after. Days 2021-06-07 and 2020-03-23. No LLM call.
- **Inputs:** the latest risk-model snapshot dated **before** the day (assert it has SPY); the regime with `state.as_of == day` (from the store, else `regime_at`; record which); `market_inputs`; NAV = `fund.initial_capital`; the shipped `zero_alpha` prior.
- **Pods:** real Systematic; real Stat-Arb (a cold draft takes about 5–6 minutes a day: run it in the background); the recorded Global Macro proposal; the synthetic Fundamental views of Stage 41 and synthetic Event weights of gross ≤ 0.20, both labelled synthetic.
- **Runs per day:** (1) from cash. (2) Run 1's `pod_targets` × (1 + U(−0.2, 0.2)), seeded. (3) From cash with `max_turnover` 4.0, labelled a diagnostic. (4) Run 3's `pod_targets` as the book, same proposals, the shipped cap.
- [ ] **Checks, fixed in advance.** If one fails, stop and ask before changing anything.
  - K1 the status is `OPTIMAL` or `RELAXED`, and the **oracle** finds no breach;
  - K2 `σ ≤ t·(1 + 1e-9)`; in run 3, `|σ/t − 1| ≤ 0.005` or a cap other than `vol` and `turnover` binds;
  - K3 beta to SPY in [−0.10, 0.30], by the oracle;
  - K4 one `optimize` < 3 s, data loading excluded;
  - K5 two identical calls are bit-identical;
  - K6 `Σ pod_targets = weights` (1e-12); the box holds;
  - K7 no solver fallback.
- [ ] **Report only:** per pod: status, names, gross, vol against budget, `λ_eff`, `dust_gross`, the share of gross kept after netting; for the fund: scalar, `t`, σ, gross, net, beta, turnover, sector nets, styles, binding limits, relaxations; how often beta binds and the gross it costs; run times; realised vol over the next 21 sessions against ex-ante (in-sample, not used for any choice); the first snapshot date that has SPY.

**End of P4:** full suite, push, CI, report.

---

## Part P5 — coverage and mutation (its own executor)

### Task 16 — Coverage and mutation (C5, C13, C14, T:m5)
- [ ] **Coverage:** 100% line and branch on the three modules, and on the lines this stage added elsewhere (from `git diff main`): `--cov=src/atlas/portfolio --cov=src/atlas/core --cov=src/atlas/quant/metrics --cov-branch`. Anything excluded is justified. Output in `artifacts/coverage/`.
- [ ] **Mutation:** mutmut 3.8.1 on a `git archive HEAD` copy in `$TMPDIR`, following Stage 41's `artifacts/mutation/run.sh`, for the three modules. `-m "not timing" -k "not test_property_"`; `OPENBLAS_NUM_THREADS`, `VECLIB_MAXIMUM_THREADS`, `OMP_NUM_THREADS` and `LOKY_MAX_CPU_COUNT` = 1. Time a dry run first and record the estimate; the budget is about 2 hours a run; if it will take more, ask. No other checks while it runs.
- [ ] Re-run each survivor in a plain process. It is then **killed** by a new test or **equivalent** with a reason.
- [ ] **Equivalence rule, fixed in advance:** `<` against `<=` (or `>` against `>=`) between two continuous solver outputs, where equality has probability zero, is equivalent. Each one is still listed with its diff. The rule never covers a comparison with a config value, a limit or a validated bound.
- [ ] `artifacts/mutation/mutation-summary.md`: totals, killed, equivalent with reasons, timeouts.

**End of P5:** push, CI, report.

---

## Part P6 — verification and records

### Task 17 — Verification
- [ ] Merge `main` into the branch if it has moved.
- [ ] Run, in this chat, on the final commit: `uv run pytest tests/unit/portfolio/test_optimizer.py -q`, `uv run pytest -q`, `make check`, `make test-integration`. Raw output in `artifacts/`; read the exit lines.
- [ ] `verification.md`: the evidence block; each acceptance criterion **and each brief task and in-scope bullet** with a test name or file; the in-model statement of R8. Leave the Audit block to the auditor.
- [ ] `PROGRESS.md`: the hand-off note (what was built, the R17 deviations, the evidence summary, and **for later stages** (with the hand-off obligations at the end of Tasks 8c and 8d; tell Stage 43 that the risk-model checkpoint follows it, before Stage 44): 43 hedges enter as fixed holdings and Kelly applies per pod with `pod_mu`; 43 and 44 re-apply the attribution rule after they change the book; 44 uses `ConstraintSet` for RESIZE; 45 de-grosses through `LimitsConfig`; 49 sets the budgets; 52 reconciles `w0`; 62 routes the alerts). Update the Backlog items this stage closes or moves. The stage stays `IN PROGRESS`.
- [ ] Commit, push, CI, report.

### After Task 17
1. The orchestrator starts the auditor (`claude-sonnet-5-6`, `high`). `FAIL`: fixes test-first by an executor, then a re-audit.
2. `PASS`: the orchestrator decides `DONE`. An executor changes the Result line of `verification.md` from `NOT YET VERIFIED` to `ALL CRITERIA VERIFIED` (Stage 43's gate check looks for these words, Rule 4.4; only when every box above it is ticked with evidence), ticks the box, commits `stage-42: Portfolio optimizer (cvxpy)`, merges into `main`, re-runs `uv run pytest -q` and `make check` on the merged result, pushes both, checks CI and records the hashes (Rule 6A).

---

## Decisions-log rows (Task 0b; dated 2026-12-23, Stage 42, one row each)
1. **Two readings of the objective.** λ is not a parameter: the vol cap is a constraint and λ is its dual (R2). Borrow is charged on shorts only, although the brief writes `‖w‖₁·borrow` (R3).
2. **Solvers:** CLARABEL → SCS → OSQP. The brief names OSQP, so it stays, last, on a QP form, because it cannot solve the vol cone (R5; Rule 3).
3. **Each pod is sized on its own pod-alone posterior** (R6). Closes Backlog D11 for Stage 42.
4. **What a pod without a usable proposal does:** held shrink-only, with the reasons and alerts of R6. A proposal older than Black-Litterman's age limit does not close the names it leaves out. Weight proposals are valid on their own day only.
5. **Budgets are variance shares,** `σ_p = √b_p·t`; the fund cap is `t_eff`; unused budget is not passed to other pods and nothing is scaled up (R8). Reverses v1's scale factor k.
6. **Netting** is a shrink-only tracking-error projection; cuts are shared by the pods on the side of the net position (R9).
7. **Hard and soft limits:** turnover, then style, may be relaxed, by the least amount; every other limit is hard. Otherwise `KEPT_BOOK`, which does not apply exits (R10).
8. **Beta and sectors:** beta to SPY from the risk model; the 11 sector SPDRs count in their sector, other ETFs in none; unknown means not shortable; unusable ADV means shrink-only (R10).
9. **New limits:** `max_turnover` 1.00 per call and `min_position` 0.0025. `max_turnover`, `cost_aversion` 2.0, `held_horizon_sessions` 21 and `dust_alert_share` 0.25 are judgements, not tuned (R14).
10. **Dust** is dropped and re-solved at both levels; a failed re-solve keeps the last good book (R7, R9). It can remove one leg of a pair: reported and alerted, not solved here.
11. **The risk-model bias is not corrected in this stage.** The model under-predicts risk by 6–10% on average (bias 1.856 in 2020). ±0.5% is in-model accuracy. The report shows the model's date and age. Raised with the owner on 2026-12-23; proposal: a checkpoint after Stage 43 and before Stage 56. Decided on 2026-12-24 ("Schedule the fix"): once Stage 43 is `DONE`, before Stage 44 starts.
12. **Collision:** the brief's "Clarabel/OSQP" against a cone-constrained problem; resolved as in row 2.

## Backlog rows (Task 0b)
- **Risk-model bias / volatility-regime adjustment** → a checkpoint once Stage 43 is `DONE`, before Stage 44 starts (owner, 2026-12-24). Impact: medium to high in stressed years. Merge the older items that point it at Stage 42.
- **Market impact in the objective** → 51.
- **Calibration of `max_turnover`, `cost_aversion` and `held_horizon_sessions`** by walk-forward → 54. Impact: medium.
- **Pair structure in `PodProposal`,** so that dust and caps drop both legs together → 43 or a checkpoint. Impact: medium at low risk scalars.
- **Sector look-through for broad ETFs** → checkpoint. Impact: low.
- **Snapshots without SPY** before about 2018 cannot be optimised: extend the model or start the backtest later → before 56. Impact: high for early backtest years. Task 15 gives the exact date.
- **Context guard:** orchestrator chats were compacted at 341k and 381k tokens while the guard assumes about 538k → tooling, outside this stage.

## Review of v1 → decisions
All 88 findings: 4 blockers, 34 major, 50 minor. In "Where", `R…` is a reading and `T…` a task of this plan (`T3` = Task 3). Full text: `artifacts/plan-review/review-v1-journal.jsonl`.

**Codebase (23)**

| Id | Topic | Decision | Where |
|---|---|---|---|
| M1 | No pod uses budget (B = 0) | Accepted: no solve, `OPTIMAL`, `target_vol` 0 | R8, R9, T3, T8 |
| M2 | Margin crosses 0 | Accepted | R4.1, T5 |
| M3 | Σb unchecked | Accepted: `ValueError` | R8, T4 |
| M4 | Proposal and book dates unchecked | Accepted, with our own same-day key for weights | R6, R11, T14 |
| M5 | Property false for held pods | Accepted: scoped by status | T12 |
| C1 | `SAMPLES` and exports | Accepted: one entry per model | T3 |
| C2 | `STAGE_42` sets, docstring tests | Accepted: three sets | T14 |
| C3 | Config scanner and types | Accepted | R14, T2 |
| C4 | `black-litterman.md` is pinned | Accepted | T14 |
| C5 | Coverage scope | Accepted, plus `quant/metrics` | T16 |
| C6 | mypy on the new modules | Accepted: override | T1 |
| C7 | Reuse `exposure_summary` and the ADV rule | Accepted: shared helper | R15, T5, T14 |
| C8 | Two model-age keys | Accepted: Black-Litterman's key only | R11, T8 |
| C9 | ADV ≤ 0 or blocked | Accepted: shrink-only | R10, T5, T14 |
| C10 | Style subset, square root of F | Accepted | R1, R10, T4, T5 |
| C11 | Mixed proposals, `{}`, missing keys | Accepted: held; flat; `.get` | R6, R15, T14 |
| C12 | Smoke inputs | Accepted | T15 |
| C13 | Timing and hypothesis tests in mutation | Accepted | R18.4, T16 |
| C14 | Two tests false as written | Accepted: restated | T6(e), T10(b) |
| C15 | Status case | Accepted: upper case | R13 |
| C16 | Log fallbacks, SCS settings | Accepted | R5, T6(h, i) |
| C17 | `binding_constraints` undefined | Accepted: defined | R10, T5 |
| C18 | Unmodelled names in kept pods | Accepted: closed; `not_proposed` | R6, T14 |

**Testability (21)**

| Id | Topic | Decision | Where |
|---|---|---|---|
| B1 | Margins, exact zeros, dust loop | Accepted | R4, R7, T5, T6(j) |
| B2 | Relaxed set has no interior | Accepted, with 2M | R10, T10(a) |
| M1 | Task order | Accepted: constraints before the solver | T5–T9 |
| M2 | Dead-band test | Accepted | T6(e, e′) |
| M3 | Closed-form tolerances | Accepted | T5, T6 |
| M4 | Independent oracle, valid strategy | Accepted | T5, T12 |
| M5 | Analytic relaxation cases | Accepted; (a) uses one held pod, so that vol does not interfere | T10 |
| M6 | B = 0, Σb, tiny σ | Accepted; the part on k is moot | R8, T8 |
| M7 | Infeasible dust re-solve | Accepted: `dust_kept` | R9, T11 |
| M8 | Level-2 oracle | Accepted, tolerance 1e-5, which is what the solver gap supports | T8 |
| M9 | Counterfactual per family | Accepted | T7 |
| M10 | Parts and pushes | Accepted: P1–P6 | Parts |
| m1 | Home of `MarketInputs` | Accepted: `constraints.py` | R15 |
| m2 | Mapping table | Accepted; mixed is held, not an error | R6, T14 |
| m3 | Solver seam | Accepted | R5, T6(h), T10(i) |
| m4 | Tiny slacks | Accepted | R10, T10(f) |
| m5 | Cost and rule of mutation | Accepted | T16 |
| m6 | Timing covers the slow paths | Accepted through a spy, no report field; `cp.Parameter` reuse not required | R18.3, T13 |
| m7 | Smoke design | Accepted | T15 |
| m8 | Singular and indefinite F | Accepted | R1, T4 |
| m9 | Level 2 must bind | Accepted through correlated pods | T9 |

**Maths (20)**

| Id | Topic | Decision | Where |
|---|---|---|---|
| N1 | Where margins apply | Accepted | R4, T5 |
| N2 | Solver noise | Accepted: snapping | R4.4, T6(j) |
| N3 | B = 0 and zero caps | Accepted; a budget of 0 closes the pod | R6, R9, T8 |
| N4 | k diverges | Moot: k is dropped | R8 |
| N5 | Dust breaks the vol target | Accepted: inside level 1 | R7, T9, T11 |
| N6 | Clarabel settings, cone form | Accepted | R2, R5, T6(b, c) |
| N7 | Relaxation bookkeeping | Accepted | R10, T10 |
| N8 | One slack per style | Accepted | R10, T10(e) |
| N9 | Analytic constructions | Accepted, simplified | T10 |
| N10 | Dead-band condition | Accepted | R3, T6(e′) |
| N11 | SCS settings and test | Accepted | R5, T6(i), T13 |
| N12 | Ties at level 1 | Accepted: 1e-6, not 1e-8 | R2, T6(d′) |
| N13 | `eigh`, `cp.multiply` | Accepted | R1, Global constraints |
| N14 | What binds | Accepted | R10, T5 |
| N15 | Same-side attribution | Accepted | R9, T8 |
| N16 | Scope of the pod property | Accepted | T12 |
| N17 | Failed dust re-solve | Accepted | R9, T11 |
| N18 | Round-trip cost | Accepted: `cost_aversion` 2.0 | R3 |
| N19 | Arguments of `solve_mvo` | Accepted: exactly one | R2, T6(l) |
| N20 | Level-2 closed forms, wording | Accepted | R1, T8 |

**Safety (24)**

| Id | Topic | Decision | Where |
|---|---|---|---|
| B1 | k passes on unused budget | Accepted: k is dropped | R8 |
| M1 | Drop reasons | Accepted | R6, T14 |
| M2 | Dates of weight proposals | Accepted: same day only | R6, T14 |
| M3 | Mixed proposals | Accepted: option (a), held | R6, T14 |
| M4 | Σb, duplicate names | Accepted | R8, T8 |
| M5 | Invalid-input tests | Accepted | R11, T6(l), T8 |
| M6 | The acceptance test must have teeth | Accepted | T12 |
| M7 | Dust on scaled sleeves | Accepted: reported, alerted, Backlog | R9, T11 |
| M8 | μ for Stage 43 | Accepted: `pod_mu`, `pod_horizons` | R15 |
| M9 | OSQP and SCS settings | Accepted | R5 |
| M10 | Risk-model bias | Accepted, points 1–6 | R8, R18.1, T6(g), T15, log row 11 |
| M11 | `project()` is Stage 44's | Accepted: removed | R9 |
| m1 | Exits per pod | Accepted | R6, T8 |
| m2 | Held pods and `KEPT_BOOK` fields | Accepted; exits are not applied in `KEPT_BOOK` | R10, T10(g) |
| m3 | Weight-pod cap, omitted names | Accepted: `σ_p`; `not_proposed` | R6, R7, T14 |
| m4 | `s_i = 0`; later stages | Accepted | R9, T8, T17 |
| m5 | Dated regime and market inputs | Accepted; Stage 45 through limits | R8, R11, T4 |
| m6 | False `infeasible` | Accepted | R5, T6(h) |
| m7 | Tolerance of 5(b) | Accepted: 1e-5 for λ | T6(b) |
| m8 | Hedge view when gross binds | Accepted: asserted and documented | R2, T8, T14 |
| m9 | ADV helper, sector labels | Accepted | R15, T5, T14 |
| m10 | Turnover claim | Accepted: measured; the cap is per call | R14, T15 |
| m11 | Missing rows | Accepted | Rows above, R17 |
| m12 | Stage 43 hedges, `w0_fund` | Hedges as fixed holdings: hand-off note. `w0_fund`: not an input (Stage 52) | R15, T17 |
