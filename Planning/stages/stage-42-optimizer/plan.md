# Stage 42 — Portfolio optimizer (cvxpy) · Plan v2

> **v2 — UNFINISHED DRAFT. DO NOT EXECUTE.** Written so far (2026-12-23, orchestrator part 3, `local_e5aa6ff0-ae47-475d-8e48-b8c65bf0f6eb`): the header, the global constraints and the readings R1–R17. **Missing:** the tasks (P1–P6), the Decisions-log and Backlog rows, and "Review of v1 → decisions" (88 findings). See `handoffs/handoff-3.md`. v1 (`git show 7f65dcc:Planning/stages/stage-42-optimizer/plan.md`) must not be executed either: its review found 4 blockers, 34 major and 50 minor problems. The next orchestrator replaces this banner when v2 is complete.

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
- **Penalty form** (`risk_aversion > 0`, no cap) serves the closed-form tests and the OSQP fallback. `solve_mvo` takes **exactly one** of `risk_aversion` and `vol_cap`, else `ValueError`.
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

1. **Margin** goes on risk caps only: gross, net, beta, single name, sector, style, ADV, turnover, vol. It never crosses 0: `ub' = max(ub − M, 0)` for `ub ≥ 0`, `lb' = min(lb + M, 0)` for `lb ≤ 0`. A band that would invert is not tightened.
2. **Exact, no margin:** the netting box, side flags, shortability, shrink-only boxes.
3. **Pinned names are not variables.** Names that must be 0 are removed from the problem and written as exact `0.0`. Their closing trades still count: turnover gets a constant `turnover_offset = Σ_pinned |w0_i|`, unmodelled names included.
4. **After an accepted solve:** clip to the exact box; snap within `_SNAP_TOL` to 0 and to the reference (`w0` at level 1, `s` at level 2); post-check at the true limits. If only the snapped book fails, use the clipped, unsnapped one.
5. "Non-empty" means gross > `_ZERO_TOL`.

### R5 Solvers
- Chain `portfolio.optimizer.solvers = [CLARABEL, SCS, OSQP]`. The brief names OSQP, so it stays (Rule 3).
- Every solve goes through one seam, `_run_solver(problem, solver) -> str` (the cvxpy status, or `"solver_error"` when `cp.error.SolverError` is caught). Tests patch this.
- Settings, as module constants: Clarabel `tol_gap_abs = tol_gap_rel = tol_feas = 1e-10`; SCS `eps_abs = eps_rel = 1e-9`, `max_iters = 100_000` (`eps` is ignored); OSQP `eps_abs = eps_rel = 1e-8`, `max_iter = 200_000`, `polish = True`.
- Accepted only if the status is `optimal` **and** the post-check passes. Anything else logs a warning `optimizer.solver_failed` (level, pod, solver, status), is added to `solver_attempts`, and moves to the next solver.
- `infeasible` counts as a solver failure when a known point (0 or `w0`) passes every constraint of that problem.
- **OSQP cannot solve the cone**, so it runs a QP form: at level 1, bisection on λ until σ is in `[(1 − vol_tolerance)·cap, cap]` (with no cap binding, the λ→0 solution); at level 2, the tracking-error QP without the vol cap, then scaling toward 0 to `t_eff`. The same post-check applies. Phase-1 problems (R10) use the conic solvers only.

### R6 What each pod wants (decided in `pod_inputs`)
Each pod is sized on its **own pod-alone posterior** (`expected_returns` with that pod's proposal only). The joint μ would make one pod trade on another's views (Backlog D11). The per-pod μ and horizons are returned for Stage 43.

| Input | Pod treatment |
|---|---|
| Proposal or book dated after `as_of` | `LookAheadError` |
| Budget 0 | Closed, reason `zero_budget` |
| No proposal | **Held** (`HELD_NO_PROPOSAL`), no alert: normal between rebalances |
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

### R7 Level 1
- **View and held pods:** R2 over the pod's free names, with `w0` = the pod's book, subject to per-name bounds, `Σ|w| ≤ mandate.max_gross` and `σ(w) ≤ σ_p`. Bounds are the intersection of the fund single-name caps, `mandate.max_weight`, the side flags, the ADV cap, shortability and any shrink-only box. 0 is always feasible.
- **Weight pods:** `target_weights × min(1, σ_p/σ(w), max_gross/gross)`; never scaled up. Name-level fund caps act at level 2.
- **Dust** (view and held pods): free names with `0 < |w| < min_position` are pinned to 0 and the pod is solved again until none is left, so the vol cap binds on the final book.
- **All solvers fail:** the pod keeps its book exactly (minus unmodelled names), `KEPT_SOLVER_FAILED`, alert; the other pods continue.

### R8 Budgets and the vol target (brief task 4)
- `t = limits.target_vol_annual × regime.risk_scalar`. A budget is a **variance share**: `σ_p = √b_p·t`. Five uncorrelated pods at budget then give exactly `t`.
- `t_eff = √(Σ_p min(σ(w_p), σ_p)²) ≤ t`; level 2 enforces `σ(w) ≤ t_eff`.
- **No scale-up.** v1's factor k gave one pod's unused budget to the others, against the brief's "within the pod's risk budget" (that is the CIO's job, Stage 49), and could diverge. Hedging pods leave the fund below `t`; the report says so.
- `Σb_p ≤ 1 + 1e-9`, each in [0, 1], unique pod names, else `ValueError`.
- **Accuracy:** `|σ/t_eff − 1| ≤ 0.005` (relative) whenever no cap other than vol binds and the pods do not offset each other. Below it, `alerts` carries `vol_shortfall` with the two numbers.
- This is accuracy **inside the model**. The stored models under-predict risk by 6–10% on average (bias 1.856 in 2020). Not corrected here (Stage 19's code; Rule 2.4). `docs/optimizer.md` and `verification.md` must say so.

### R9 Level 2: netting (brief task 3)
- `s = Σ_p w_p`. If `s` passes every fund check, including dust and `σ(s) ≤ t_eff`, then `w = s` exactly, with no solve (`solver = None`).
- Otherwise minimise the tracking error `‖[G Xᵀ(w−s) ; √(P·d)⊙(w−s)]‖² / σ(s)²` subject to all fund families and the **netting box** `w_i ∈ [min(0,s_i), max(0,s_i)]`: no new name, no flip, nothing above what the pods want.
- Only names with `|s_i| > _ZERO_TOL` are variables. All books empty: no solve, `OPTIMAL`, `target_vol = 0`.
- **Dust:** same drop-and-re-solve. If a dust re-solve fails or is infeasible, keep the last accepted book, list the names in `dust_kept`, alert. `dust_gross[pod]` reports each pod's gross lost to dust; alert above `dust_alert_share` of its level-1 gross.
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
| shortability | `w ≥ 0` if not shortable; an unknown name is not shortable | hard |
| `vol` | `σ(w) ≤ t_eff` | hard |
| `style:<name>` | `\|x_kᵀw\| ≤ max_style_exposure_sigma`, for the model's factors that are in `STYLE_NAMES` | soft |
| `turnover` | `Σ\|w − w0\| + turnover_offset ≤ max_turnover`, per call | soft |

- The 5%-of-ADV **order** cap is Stage 50's. VaR, CVaR and stress are Stage 44's.
- `binding_constraints` lists only families in this table within `_BIND_TOL` of their limit at the final book, plus `pod_gross:<pod>` and `pod_vol:<pod>`. Never pins, boxes or shortability.
- **Relaxation** (level 2 only; `relaxation_order = [turnover, style]`, first = given up first). When the full problem is infeasible, one pass from the most important soft family to the least:
  1. *style*, turnover dropped: minimise the largest slack, then, holding it, the sum of slacks (one slack per style);
  2. *turnover*, styles held at their relaxed limits: minimise the slack;
  3. solve the main problem.
- For each slack `s* > _ZERO_TOL`: record `Relaxation(constraint, limit, relaxed_to = limit + s* + 2M)`; the solver gets `relaxed_to − M`; the post-check uses `relaxed_to`. A slack at or below `_ZERO_TOL` keeps the true limit; if the main solve then fails as infeasible, record it at `limit + 2M` and retry once.
- A family missing from `relaxation_order` is never relaxed. Phase 1 infeasible, or every solver failing anywhere here → **`KEPT_BOOK`**.
- **`KEPT_BOOK`:** the target is `w0` exactly, `pod_books = pod_targets =` the current books, `closed` and `dust` empty, at least one alert, and an error log `optimizer.kept_book`. Exits are **not** applied (the brief: "keep the current book"); the alert names them.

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
- `PodStatus`: `OPTIMIZED`, `WEIGHTS`, `WEIGHTS_SCALED`, `FLAT`, `HELD_NO_PROPOSAL`, `HELD_MIXED_PROPOSAL`, `HELD_STALE_WEIGHTS`, `HELD_NO_USABLE_VIEW`, `ZERO_BUDGET`, `KEPT_SOLVER_FAILED`.
- `Relaxation{constraint, limit, relaxed_to}`, `relaxed_to > limit`.
- `OptimizerReport`:
  - the brief's fields: `status`, `binding_constraints`, `ex_ante_vol: float ≥ 0 | None`, `beta: float | None`, `relaxations`;
  - fund: `as_of`, `target_vol ≥ 0` (`t_eff`), `fund_target_vol > 0` (`t`), `risk_scalar` in (0, 1], `gross`, `net`, `turnover`, `solver: str | None`, `solver_attempts: tuple[NonEmptyStr, ...]`, `model_as_of: date`, `model_age_sessions: int ≥ 0`;
  - pods: `pod_status`, `pod_books`, `pod_targets`, `pod_vols`, `pod_vol_budgets`, `pod_risk_aversion`, `dust_gross` (all `NameMap`);
  - `closed: NameMap[tuple[Symbol, ...]]` (reason → names), `dust`, `dust_kept`, `alerts`.
- Validators: `OPTIMAL` ⇒ no relaxation; `RELAXED` ⇒ at least one; `KEPT_BOOK` ⇒ at least one alert; `target_vol ≤ fund_target_vol·(1 + 1e-9)`; `ex_ante_vol` and `beta` are None only for a `KEPT_BOOK` that holds an unmodelled name.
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

### R15 Public interface
```python
# constraints.py  (imports nothing from optimizer.py)
@dataclass(frozen=True)
class MarketInputs:            # as_of; nav (USD); adv_usd: pd.Series (NaN = unusable); shortable: pd.Series[bool]
@dataclass(frozen=True, eq=False)
class ConstraintSet:           # symbols (sorted), lower, upper, betas, sectors, styles, factor form, w0, turnover_offset, limits, vol_cap
def build_constraint_set(symbols, model, market, *, w0, limits, vol_cap, config, turnover_offset=0.0) -> ConstraintSet
def cvxpy_constraints(w, cs, *, drop=frozenset(), relaxed=None) -> dict[str, list[cp.Constraint]]
def check_constraints(weights: pd.Series, cs, *, relaxed=None) -> tuple[Breach, ...]
def active_constraints(weights: pd.Series, cs) -> tuple[str, ...]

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
def solve_mvo(mu, cs, *, vol_cap=None, risk_aversion=None, costs=None, borrow=0.0, tie_break=0.0, solvers=...) -> MVOSolution
def optimize(pods: Sequence[PodInput], model, market, *, as_of, regime, config=None, calendar=None) -> OptimizerResult
def pod_posteriors(proposals, model, *, as_of, universe, market=None, trust=None, config=None, calendar=None) -> dict[str, BLResult]
def pod_inputs(proposals, posteriors, books, *, as_of, config=None, budgets=None, calendar=None) -> tuple[PodInput, ...]
def market_inputs(view, symbols, *, nav, as_of) -> MarketInputs
```
- `check_constraints` reuses `exposure_summary` (skipping `UNCLASSIFIED`) and `factor_exposures`. The ADV-coverage rule moves into one helper in `quant/metrics/liquidity.py`, used by `liquidity_from_view` and `market_inputs`.
- `pod_inputs` covers every configured pod that has a proposal or a non-empty book. `views_by_pod.get(pod, ())`: a pod with no placed view has no key.
- The caller keeps `w0 = Σ` pod books. Reconciling it with the ledger is Stage 52's.

### R16 Out of scope
Kelly, cost hurdle, stops, hedges (43); RESIZE, VaR/CVaR, stress (44–46); CIO budgets (49); order caps (50); impact (51); audit events (55); alert channels (62); the risk-model bias (owner's decision pending).

### R17 Deviations from the brief (list them in the hand-off note)
Borrow on shorts only (R3). OSQP last, on a QP form (R5). λ through the cone's dual (R2). No others.
