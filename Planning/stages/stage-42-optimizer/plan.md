# Stage 42 — Portfolio optimizer (cvxpy) · Plan

> **v1 — reviewed draft, DO NOT EXECUTE** (written 2026-12-17, orchestrator). A read-only review found 4 blockers, 34 major and 50 minor problems in it. The working decisions on them are in [handoffs/handoff-1.md](handoffs/handoff-1.md). The continuing orchestrator writes v2 from this text and those decisions; executors start only on v2.

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Kick-off (owner's words):** "please plan, execute and audit stage 42" (2026-12-17). It is planned, executed and audited in one go, with no review pause for the owner (`Project.md` Rule 9.5.2; memory "plan then execute").
- **Roles (`Project.md` Rule 9):**
  - **Orchestrator:** chat "Stage 42 plan and audit" (`local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`), `claude-opus-5-5` at `xhigh` (confirmed with `get_session` "self", 2026-12-17). It plans, decides and advises, and executes nothing.
  - **Executor:** chat "Stage 42 executor — gate check and setup" (`local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`), `claude-sonnet-5-5` at `medium`, `use_worktree: false` (this worktree). It did Task 0 and then does Tasks 1–16 in order. It asks the orchestrator with `SendMessage` instead of guessing.
  - **Auditor:** one `start_session` chat (`claude-sonnet-5-5`, `high`), started once the executor reports Task 16 done, committed and pushed.
- **Gate check (Rule 4, Rule 9.5.1):**
  - Stage 41 is `DONE`. The `PROGRESS.md` box is ticked, and [stage-41 verification.md](../stage-41-black-litterman/verification.md) says ALL CRITERIA VERIFIED, with audit and re-audit PASS.
  - CI on `bdf572d` (the stage branch's base, = `main`): main run 50084900074 success; branch run 50084831200 success.
  - Gate of record: the executor's `uv run pytest -q` on `bdf572d` → see `artifacts/gate-pytest-bdf572d.txt` and the first `worklog.md` entry.

## Collisions with the overall plan, and readings of the brief
No collision with the roadmap or the spec. They agree with the brief:
- spec §1.3 ("calibrated views that feed a Black-Litterman / mean-variance optimiser with risk budgets");
- §3 principle 1 ("only the optimiser turns views into weights; the risk engine can resize or veto anything") and principle 6 (fail safe: no new risk);
- §5 step 10; §8 pod risk budgets (30/25/15/20/10%);
- §9 limits (target vol 10%, gross ≤ 200%, net −10…+40%, beta to SPY −0.10…+0.30, single name 5% long / 3% short, sector net ±15%, style ±0.5σ, liquidation in ≤ 3 days at 10% ADV);
- §11 ("Optimisation | cvxpy (OSQP/Clarabel)").

`OptimizerReport` is a new contract next to spec §7's, an extension as Stage 41's `ExpectedReturns` was.

Some readings go beyond the brief's literal words. Each gets a Decisions-log row:
- **R3, λ calibration.** "λ calibrated to hit the target vol" is computed exactly, as the multiplier of an ex-ante vol constraint.
- **R4, borrow.** The borrow fee applies to shorts only.
- **R6, solver chain.** It is Clarabel → SCS. OSQP is left out because it cannot solve the second-order-cone vol constraint.
- **R7 and R8:**
  - each pod is optimised on its own pod-alone posterior;
  - a risk budget is a variance share.
- **R11, hard and soft constraints.** Only turnover and style caps can be relaxed. Every relaxation is the smallest one needed.
- **R19, two new limits.** `limits.max_turnover` = 1.00 and `limits.min_position` = 0.0025.
  - The brief takes both from `limits.yaml`, but neither exists yet.
  - Spec §9 has neither. Adding keys is not a spec edit.

## Readings — R1–R19

### R1 Units
- **Weights** are fractions of NAV, shorts negative. They live in `TargetPortfolio` and in every pod book.
- **μ** is the annual simple arithmetic rate from Black-Litterman (`ExpectedReturns.mu`, Stage 41 R1).
- **Σ** is the annual covariance from the risk model: `Σ = P · (X F Xᵀ + diag(d))`, with `P = quant.features.sessions_per_year` (252) and `X`, `F`, `d` the model's daily arrays (R2). It is used only in factor form (never as a dense N×N matrix): `wᵀΣw = ‖Lᵀ Xᵀ w‖² + Σ_i P·d_i·w_i²`, where `L = chol(P·F)`.
- **Vol** is annual: `σ(w) = √(wᵀΣw)`. Target vol is `limits.target_vol_annual × risk_scalar` (R8).
- **Costs (R5):** a one-way cost rate `c = backtest.costs.half_spread_bps / 1e4` per unit of NAV traded, amortised to an annual rate per name: `κ_i = cost_aversion × P / h_i`, where `h_i` is the name's view horizon in sessions (`BLResult.horizon_days`). The objective's cost term is `Σ_i κ_i · c · |w_i − w0_i|`, in annual return units like μ.
- **Borrow (R4):** `b = backtest.costs.borrow_gc_annual` (annual) on the short leg, times `borrow_aversion`: `γ · b · Σ_i max(−w_i, 0)`.
- **ADV and NAV:** ADV is in USD (`DataView.adv`'s `adv_usd`) and NAV in USD, so the position cap in weight terms is `max_liquidation_days × liquidation_adv_frac × ADV_i / NAV` (R10).
- Every public function's docstring states its units (protocol §5).

### R2 Which covariance
- The optimiser uses the **risk model's Σ** (R1), not `BLResult.sigma_bl`.
- Reasons:
  1. The brief says vol targeting is "ex-ante via the risk model".
  2. The pre-trade risk engine (Stage 44) measures risk with the same model, so the optimiser and the engine agree and an optimiser book is not resized for a covariance difference.
  3. The factor form solves 500 names about 5× faster than a dense Σ (probe: Clarabel 0.024 s vs 0.133 s per re-solve).
  4. `M` in Σ_BL is the uncertainty of the mean. For a vol-targeted book it changes the scale by about τ (5%), which the vol target absorbs.
- `docs/black-litterman.md` (which calls `sigma_bl` "the optimiser's covariance", line ~186, and lists the covariance choice under "Left to later stages", lines ~204–205) is updated in Task 13 to say so.

### R3 Objective and λ calibration (brief tasks 1 and 4)
- Brief objective: `max μᵀw − λ·wᵀΣw − κ·‖w − w₀‖₁·cost − γ·‖w‖₁·borrow`, "risk aversion λ calibrated to hit the target vol".
- **Production form (vol-cap form):** `max μᵀw − costs − borrow` subject to every constraint and `σ(w) ≤ σ_cap` (a second-order cone, `cp.norm(cp.hstack([Lᵀ(Xᵀw), √(P·d) ⊙ w])) ≤ σ_cap`), with a base risk aversion of 0.
  - By the KKT conditions, the solution equals the solution of the brief's penalty form with λ = λ_eff, where `λ_eff = y / (2 σ_cap)` and `y` is the dual value of the cone constraint (when it binds).
  - So the vol-cap form *is* the brief's λ calibration, computed exactly in one solve. The probe hit 10%, 5% and 3% to 1e-6 relative in about 0.06 s; λ bisection needed 7–9 solves and was off by up to 0.25%.
  - `λ_eff` is reported per optimised pod.
- **Penalty form** `max μᵀw − λ·wᵀΣw − costs − borrow` (no vol cap) is kept in the same solver function (`risk_aversion > 0`, `vol_cap=None`). It is used by:
  - (a) the closed-form test of brief task 1;
  - (b) the equivalence test: re-solving the penalty form at λ_eff, with the same other constraints, returns the vol-cap solution to 1e-6.
- **Closed forms (unconstrained, no costs):**
  - penalty form `w* = Σ⁻¹μ / (2λ)`;
  - vol-cap form `w* = σ_cap · Σ⁻¹μ / √(μᵀΣ⁻¹μ)` with `λ_eff = √(μᵀΣ⁻¹μ) / (2σ_cap)`.
- **Why base risk aversion 0.** A vol-targeted book spends its risk budget whenever it has alpha. The cost dead-band (R5) stops trades whose amortised cost exceeds their alpha. Stage 43's Kelly cap and cost hurdle bound weak alpha further (brief 43). Any other base λ would be a tuned parameter (Rule 8.3).

### R4 Borrow on shorts only
- The brief writes `γ·‖w‖₁·borrow`, which charges a borrow fee on longs too.
- A borrow fee is paid on short positions only: `backtest.costs.borrow_gc_annual` is "for shorts". So the term is `γ · b · Σ max(−w_i, 0)`, which is convex and linear in the short leg.
- Charging longs would penalise every long as if it were financed at the stock-borrow rate, a modelling error (Rule 8.2).

### R5 Costs
- The linear half-spread is the cost model (`backtest.costs.half_spread_bps` = 5), amortised as in R1.
- Market impact (`impact_k · σ · √(Q/ADV)`) is not in the objective:
  - it is a ^1.5 power of the trade;
  - the brief's objective is L1;
  - Stage 51 refines costs.
- Backlog item → 51.
- Commissions are 0 in config.

### R6 Solvers
- **Chain** `portfolio.optimizer.solvers` = `[CLARABEL, SCS]`, tried in order.
  - Clarabel is an interior-point conic solver, accurate to about 1e-8.
  - SCS is a first-order conic solver, shipped with cvxpy, used here with tightened tolerances.
- **OSQP is not in the chain.** It solves quadratic programs only and cannot solve the second-order-cone vol constraint of R3 (cvxpy refuses the problem). The brief's "Clarabel/OSQP" names a pair; spec §11 lists the library and does not fix the chain. Using λ bisection on QPs just to admit OSQP would make every solve 7–9× more expensive and inexact (Rule 8.2).
- **Accepted solution.** A solution is accepted only when:
  - (a) cvxpy's status is `optimal`;
  - (b) a numpy post-check (`check_constraints`, R10) of the solution against the **true** limits passes, with tolerance `_CHECK_TOL = 1e-9`.
- The solver is given every limit tightened by `_MARGIN = 1e-6` (NAV units; relative for the vol cap), so solver error stays inside the true limit.
- Any other status (`optimal_inaccurate`, `user_limit`, `infeasible_inaccurate`, `solver_error`, …), a `cp.error.SolverError`, or a failed post-check moves on to the next solver.
- `infeasible` from a solver is not retried with the next solver. It goes to R11.
- If every solver fails, the fail-safe of R11 applies (kept book).
- `_MARGIN`, `_CHECK_TOL` and the binding tolerance `_BIND_TOL = 1e-5` are numerical tolerances. They are module constants with docstrings, not config keys (Stage 41 R2 precedent).
- **Determinism (Stage 56):**
  - symbols sorted;
  - fixed solver settings;
  - a fresh `cp.Problem` per call (no state carried between calls; Parameters may be reused within one call);
  - no randomness.
  - Two identical calls must give bit-identical weights (test).

### R7 Two-level allocation (brief task 3): level 1, the pods
- **Each view pod is optimised on its own pod-alone posterior.**
  - `pod_posteriors()` calls Stage 41's `expected_returns` with that pod's proposal only, on the same model, universe, `market` and trust as the joint call.
  - The pod's μ is `expected.mu` restricted to `views_by_pod[pod]` (the names it placed), with `horizon_days` for κ.
- This decides Backlog D11 → 42 (PROGRESS ~716, docs/black-litterman.md ~150) and Backlog ~724:
  1. With two levels, each pod's book must express its own forecast. The joint μ (or a pod's joint `source_contributions` entry plus the prior) would make pod B trade on pod A's views, for example go long a name B shorts.
  2. Pod-alone posteriors remove the cross-pod coupling's market component (D11: +3.7 pp on 2021-06-07) at its source.
  3. `prior_only` is clean per pod.
  - The joint posterior stays the fund-day record for Stage 55, and its contributions stay the attribution.
- **View pod, level 1.**
  - Problem: `max μ_pᵀw − costs − borrow`, with `w0_p` = the pod's current book, subject to:
    - per-name bounds;
    - pod gross `Σ|w| ≤ mandate.max_gross` (Backlog ~703: a views-only pod's `max_gross` binds at sizing);
    - `σ(w) ≤ k·σ_p` (R8).
  - Per-name bounds are the intersection of:
    - the fund single-name caps;
    - the pod mandate's `max_weight` (if set) and its side flags (`long_allowed`, `short_allowed`);
    - the ADV position cap;
    - shortability (R10).
  - The variables cover the pod's placed names only.
  - Every other name the pod holds goes to 0: the `PodProposal` contract says "a held name that is in neither (views nor weights) is closed".
  - That includes names whose view BL dropped (`expired`, `stale`, …). Spec §3.6: an expired or stale view is a guess; the pod's next proposal re-states it.
- **`prior_only` view pod** (no view placed: Backlog ~722, docs ~166). The pod is **not optimised**. Its level-1 book is its current book `w0_p`, with its explicit `exits` set to 0. It is reported in `kept_pods` with reason `prior_only`.
- **Weight pods** (Stat-Arb, Event-Driven: `target_weights`, no views; BL ignores them).
  - Their level-1 book is their `target_weights`, scaled **down only** to `k·σ_p` when its vol is above that (a pod-sized book is never scaled up).
  - Exits are 0.
- **A pod with no proposal** (none passed) keeps its current book: `kept_pods` reason `no_proposal`.
- **Names outside `model.symbols`** (no risk estimate, Stage 19 hand-off) go to 0 at level 1 and are listed in `closed["unmodelled"]`.
- **A level-1 solver failure** (all solvers fail; R6) keeps that pod's current book (`kept_pods` reason `solver_failed`, an alert) and the run continues. A level-1 problem is never infeasible, because w = 0 satisfies every level-1 constraint.

### R8 Risk budgets and vol targeting (brief task 4)
- **Fund target:** `t = limits.target_vol_annual × risk_scalar`.
  - `risk_scalar` is `RegimeState.risk_scalar`, an input validated to [`MIN_RISK_SCALAR`, `MAX_RISK_SCALAR`] = [0.25, 1]. The caller passes it, so Stage 59 can ablate it.
  - Stage 42 uses today's scalar table unchanged; the rule is re-chosen in Stage 43 (owner decision 2026-11-05).
- **A risk budget is a variance share.**
  - Pod p's vol budget is `σ_p = √b_p · t`, with `b_p = pods.<p>.risk_budget` (`CapitalAllocation.risk_budgets` from Stage 49 later; same unit).
  - If the pods' books were uncorrelated, each pod's share of fund variance would equal its budget, and the fund's vol would be `t·√B`.
  - A vol share (`σ_p = b_p·t`) would run five uncorrelated pods at 4.7% instead of 10%.
- **Budget in use.**
  - `B = Σ b_p` over the pods whose level-1 book is non-empty. The effective fund target is `t_eff = t·√B`.
  - So a disabled or idle pod's budget stays unused (config comment "A disabled pod's budget stays unused"), and with every pod in use `t_eff = t`.
- **Correlation correction (budget scale k).** Level 1 runs with `k = 1`, then repeats with `k ← k · t_eff / σ(s)`, where `s = Σ_p w_p` is the pod sum.
  - It stops when `|σ(s)/t_eff − 1| ≤ vol_tolerance` (0.005), or after `max_budget_passes` (4).
  - Only optimised view pods move with k. Kept pods are fixed, and weight pods only scale down.
  - `k` is reported. When σ(s) = 0, k = 1 and the loop stops.
- **Level 2 caps the fund at `σ(w) ≤ t_eff`** (hard).
- **Accuracy (brief task 4: "within ±0.5% of target").** Read as **relative**: `|σ/t_eff − 1| ≤ 0.005`. That is stricter than ±0.5 percentage points.
  - It is met whenever the target is reachable, i.e. no cap other than the vol cap binds before it. The test covers:
    - one pod;
    - correlated pods (level 2 binds);
    - uncorrelated pods;
    - negatively correlated pods (k > 1).
  - When caps bind first, the book stays below target. The report names the binding constraints and the shortfall; it never scales a capped book up.
- **Risk-model bias** (Backlog ~572/~600: the stored models under-predict out of sample by 6–10%, regime-dependent, 0.75–1.86 by year).
  - Not corrected in Stage 42. A constant multiplier would over-shrink calm years; a volatility-regime adjustment of the factor covariance is a risk-model change (Stage 19's code), out of this brief's scope (Rule 2.4).
  - Partial mitigations exist: the regime scalar cuts the target in high-vol regimes, and Stage 45 de-grosses when realised vol exceeds 1.5× target.
  - Backlog item with impact (R17).

### R9 Level 2: netting (brief task 3)
- **Target:** the pod sum `s = Σ_p w_p` (level-1 books after the final k).
- **Problem (shrink-only tracking-error projection):**
  - `min (w − s)ᵀ Σ (w − s)`, i.e. the ex-ante tracking error to the pod sum, in factor form;
  - subject to every fund constraint (R10), with turnover and style soft (R11);
  - plus `σ(w) ≤ t_eff` and the **shrink-only box** `w_i ∈ [min(0, s_i), max(0, s_i)]`.
- **Why shrink-only:**
  - the fund never holds a name more than the pods want in total, never flips a direction, and never adds a name no pod holds;
  - names outside `supp(s)`, including every exit, are 0;
  - w = 0 satisfies the box, so only the soft families can make level 2 infeasible (R11);
  - hedging is Stage 43's overlay.
- **Why tracking error (Σ-metric) rather than plain Euclidean distance.** It removes a breach where it costs the least risk-adjusted change. For example, a beta-band breach is cut mostly from the names whose risk is mostly market. Σ is positive definite, so the projection is unique.
- **Pod attribution.** `r_i = w_i / s_i ∈ [0, 1]` for s_i ≠ 0. Each pod's post-netting target is `r_i · w_p,i`; these are reported as `pod_targets` and sum exactly to the fund book.
  - So a pod's attributed book never exceeds its level-1 book in any name, and its mandate still holds.
  - Stage 50 tags orders with pods from these.
- **`project()`.** The same projection, without the shrink-only box and without the vol cap if not asked for, is exposed as `project(target, cs, …)` for Stage 44's RESIZE ("optimiser-based projection onto the feasible set … re-using Stage 42 constraints").

### R10 The constraint set (`constraints.py`, brief task 2)
A `ConstraintSet` (frozen dataclass) holds, for sorted symbols:
- per-name lower and upper bounds, with their sources;
- betas to the benchmark;
- sector membership;
- style exposures;
- the limits, w0 and the factor form.

`cvxpy_constraints(w, cs, …)` returns the constraints grouped by family name. `check_constraints(weights, cs)` is a pure-numpy check that returns `tuple[Breach, ...]`, in the units of `LimitsConfig`. `active_constraints(weights, cs)` returns the names of active constraints. Stage 44 reuses all three.

Families (report names in brackets):
- **Gross** `Σ|w_i| ≤ max_gross` [`gross`].
- **Net** `net_min ≤ Σw_i ≤ net_max` [`net_min`, `net_max`].
- **Beta** `beta_min ≤ Σβ_i w_i ≤ beta_max` [`beta_min`, `beta_max`].
  - β_i is the ex-ante beta to `fund.benchmark` (SPY) from the risk model: `β_i = Σ_{i,SPY} / Σ_{SPY,SPY}`.
  - SPY must be a row of the model (ETF extension, Stage 19); if it is missing, `DataError` (the beta band cannot be checked).
  - `BLResult.beta` (beta to the cap-weighted universe) is not used.
  - Stage 41 D11's market component is bounded here.
- **Single name** `−max_single_short ≤ w_i ≤ max_single_long` [`single_long:<sym>`, `single_short:<sym>`]. ETFs included.
- **Sector net** `|Σ_{i∈S} w_i| ≤ max_sector_net` for each GICS sector S [`sector:<name>`].
  - A stock's sector is its one-hot sector in the model (`sectors_of`).
  - A sector SPDR's sector comes from the new config map `portfolio.optimizer.etf_sectors` (XLB→Materials, XLC→Communication Services, XLE→Energy, XLF→Financials, XLI→Industrials, XLK→Information Technology, XLP→Consumer Staples, XLRE→Real Estate, XLU→Utilities, XLV→Health Care, XLY→Consumer Discretionary; names exactly as `quant.risk_model.factor_model.sectors`).
  - Other ETFs (SPY, QQQ, TLT, GLD, …) are unclassified and not sector-capped. Their ETF-row sector betas are not identified (Stage 19), and look-through needs holdings data. Backlog.
- **Style exposure** `|x_kᵀ w| ≤ max_style_exposure_sigma` for each of the 8 styles in `STYLE_NAMES` [`style:<name>`].
  - The model's styles are cap-weighted mean 0 and equal-weighted std 1, so `x_kᵀw` is in "σ × NAV", the unit of the limit.
  - The market factor and the sectors are not style factors. The `beta` style is low-vol, not beta to SPY.
  - Soft (R11).
- **Liquidity (position)** `|w_i| ≤ max_liquidation_days × liquidation_adv_frac × ADV_i / NAV` [`adv:<sym>`]. That is 0.30 × ADV_usd / NAV: "position liquidates in ≤ 3 days at 10% ADV" (spec §9).
  - A name with no usable ADV (missing, or covering less than `quant.metrics.adv_min_coverage` of the window) gets the **shrink-only** bound `w_i ∈ [min(0, w0_i), max(0, w0_i)]`: it may be cut, never increased (no new risk).
  - The **order** cap `max_order_adv_frac` (5% ADV per order) is Stage 50's: it splits oversized orders across days (brief 50).
- **Shortability** `w_i ≥ 0` where `is_shortable` is False [`shortable:<sym>`].
  - An unknown or unreadable instrument counts as not shortable (fail safe; precedent `event_driven.py` ~1490).
  - A held short in a name that has become unshortable is covered.
- **Turnover** `Σ|w_i − w0_i| ≤ max_turnover` (one-way, fraction of NAV per optimisation; new key, R19) [`turnover`]. Soft (R11).
- **Minimum position** (dust, new key `min_position` = 0.0025): every nonzero `|w_i| ≥ min_position` [`dust`]. This is not convex: R12.
- **Vol** `σ(w) ≤ σ_cap` [`vol`] (R3, R8).
- **Pinned zeros:** exits, unmodelled names, names outside the netting support [`pinned`].
- Pod-level (level 1 only): pod gross [`pod_gross:<pod>`] and pod vol [`pod_vol:<pod>`].
- **Binding constraints** are the constraints active at the final book within `_BIND_TOL` (1e-5) of their true limit. They are reported sorted, with per-name families named by symbol.

### R11 Infeasibility: hard and soft families, and the relaxation order (brief task 5)
- **Never relaxed (hard risk caps):** gross, net band, beta band, single-name caps, sector caps, liquidity caps, shortability, the vol cap, pinned zeros and the netting box.
- **Relaxable, in this order** (`portfolio.optimizer.relaxation_order`, default `[turnover, style]`): the brief's "turnover → factor caps → …". The "…" is read as nothing else: every other family in the brief's list is a hard risk cap.
- **Why level 2 can be infeasible at all.** With the shipped limits, w = 0 meets every hard family (0 ∈ the net and beta bands, and the boxes contain 0). So infeasibility needs a soft family, for example:
  - a turnover cap smaller than the exits and cuts the hard caps force;
  - style caps combined with a config whose bands exclude 0 (`net_min > 0`), which `LimitsConfig` allows.
- **Minimal relaxation, lexicographic.** When the full problem is `infeasible`, for i = 1, 2, …, the families `order[:i]` get one scalar slack each (the limit becomes `limit + s_f`, `s_f ≥ 0`; one common slack for all 8 style caps). Then:
  - from the most important of them (`order[i−1]`) down to the least, solve a phase-1 problem `min s_f`, with the families not yet fixed dropped and those already fixed held at `limit + s_f* + _MARGIN`;
  - if every phase-1 problem is feasible, solve the main problem with the relaxed limits;
  - if that is optimal and passes the post-check, the result is `RELAXED`, recording `Relaxation(constraint, limit, relaxed_to)` for every family whose slack is above `_BIND_TOL`;
  - if a phase-1 problem is infeasible, go to i + 1.
  - So the less important family absorbs as much as is needed before the more important family is touched, and each one by the least amount.
- **When even every relaxation fails** (hard caps contradict each other, e.g. `net_max < 0` with no shortable name), or every solver fails, the status is `KEPT_BOOK`:
  - the target is the current fund book `w0`, unchanged;
  - the report carries an alert;
  - an error-level log line `optimizer.kept_book` with the reason is written (R14).
  - `w0` may itself breach a cap after market moves. That is "no new risk", and Stage 44 resizes it.
- The pods' requested exits are not applied in a kept book: the brief's "keep the current book" is read literally. They are listed in the report.

### R12 Minimum position (dust)
- After an accepted level-2 solution, every name with `0 < |w_i| < min_position` is pinned to 0 and level 2 is solved again (with the relaxation procedure of R11). This repeats until no dust is left.
- Each pass pins at least one more name, so the loop ends after at most N passes (typically 1–2).
- Dropped names are reported in `dust`.
- This is the standard drop-and-re-solve heuristic. An exact minimum-position constraint is a mixed-integer SOCP, and no MISOCP solver ships with cvxpy's open solvers (HiGHS does MILP only). This gap is documented (Rule 8.6), with a Backlog item (low impact).
- A weight pod's tiny legs can fall under 0.25% after a scale-down. Both legs of a Stat-Arb pair are the same size, so they drop together unless netting shrinks one; the report lists them.

### R13 Fail safe and point in time
- The model must be dated strictly before `as_of` (`LookAheadError`) and be at most `portfolio.optimizer.max_model_age_sessions` (30) sessions old (`DataError`). This mirrors Stage 41 R12; the same model feeds BL.
- `nav > 0`, finite μ / weights / ADV, `risk_scalar` in [0.25, 1], and each pod's budget in [0, 1] are validated. A bad input raises `ValueError` / `DataError` before any solve. Never NaN into cvxpy: the probe showed NaN in a Parameter raises at assignment.
- Data errors raise; they are not swallowed. The fund pipeline (Stage 55) turns a raise into "no new risk". Only infeasibility and solver failure give `KEPT_BOOK`, as the brief says.

### R14 "Raise an alert"
- Before Stage 62 (alert channels) an alert is:
  - the report's `alerts` (non-empty) and its status;
  - an error-level structlog line (`get_logger`, carrying the run context).
- Stage 55 records the report in the audit trail. Stage 42 adds no audit event type and writes no audit events (Stage 41 precedent).
- Relaxations log a warning `optimizer.relaxed`.

### R15 Contracts
- **`OptimizerReport`, `OptimizerStatus` and `Relaxation`** go in `atlas.core.types.portfolio`: Pydantic, mypy-strict, exported, with a round-trip sample, following Stage 41's `ExpectedReturns`. Stages 44, 47, 49, 55 and 57 read the report.
- **`OptimizerStatus`** (StrEnum) values:
  - `optimal`: every constraint at its configured limit;
  - `relaxed`: solved after relaxing soft families, listed;
  - `kept_book`.
- **`Relaxation`:** `constraint` (NonEmptyStr: `turnover` | `style`), `limit` (float), `relaxed_to` (float, > limit).
- **`OptimizerReport` fields:**
  - `as_of`, `status`;
  - `binding_constraints: tuple[NonEmptyStr, ...]` (sorted);
  - `ex_ante_vol: float ≥ 0 | None`, annual. None only for a kept book that holds a name outside the model;
  - `target_vol: float > 0` (`t_eff`), `fund_target_vol: float > 0` (`t`);
  - `risk_scalar` (0, 1];
  - `beta: float | None`, the ex-ante beta to the benchmark, None as for the vol;
  - `relaxations: tuple[Relaxation, ...]`;
  - `gross ≥ 0`, `net`, `turnover ≥ 0`;
  - `solver: str | None`;
  - `budget_scale: float > 0` (k);
  - `pod_books: NameMap[SymbolWeights]` (level-1 books) and `pod_targets: NameMap[SymbolWeights]` (attributed post-netting);
  - `pod_vols: NameMap[float]` (annual, level-1) and `pod_risk_aversion: NameMap[float]` (λ_eff of optimised pods);
  - `kept_pods: NameMap[NonEmptyStr]` (pod → reason);
  - `closed: NameMap[tuple[Symbol, ...]]` (reason → names: `unmodelled`, `dropped_view`, `exit`);
  - `dust: tuple[Symbol, ...]`;
  - `alerts: tuple[NonEmptyStr, ...]`.
- **Validators:**
  - `optimal` ⇒ no relaxations;
  - `relaxed` ⇒ at least one relaxation;
  - `kept_book` ⇒ at least one alert;
  - every `relaxed_to > limit`;
  - `ex_ante_vol` / `beta` None only for `kept_book`.
- **`TargetPortfolio`** (unchanged contract): `weights` = the final fund book (non-zero entries), `hedges = {}` (Stage 43), `expected_vol` = `ex_ante_vol`, `expected_beta` = `beta`.
- **`OptimizerResult`** is a frozen dataclass in `optimizer.py`, holding `target` and `report`. It is internal, not a cross-package contract.

### R16 Inputs and builders (keeps `optimize` pure)
- `optimize(pods, model, market, *, as_of, risk_scalar, config=None, calendar=None) -> OptimizerResult`. It takes already-built inputs and does no I/O.
- `PodInput` (frozen dataclass) fields:
  - `pod`, `budget`, `mandate`;
  - `book` (current pod book, NAV fractions);
  - **exactly one of:**
    - `mu` (pd.Series, annual, the pod's placed names) with `horizon_days` (per μ name);
    - `weights`;
    - neither (`no_proposal`);
  - `exits`, `prior_only`, `dropped` (names whose views BL dropped).
- `MarketInputs` (frozen dataclass) fields: `nav` (USD), `adv_usd` (pd.Series, NaN = unusable), `shortable` (pd.Series[bool]; a missing name means False).
- **Builders** (the real-lake smoke and Stage 49 use them):
  - `pod_posteriors(proposals, model, *, as_of, universe, market, trust, config, calendar) -> dict[str, BLResult]`, for view pods;
  - `pod_inputs(proposals, posteriors, books, *, config, budgets=None) -> tuple[PodInput, ...]`. `budgets` will later be `CapitalAllocation.risk_budgets`; the default is `pods.<p>.risk_budget`;
  - `market_inputs(view, symbols, *, nav, config) -> MarketInputs`: `DataView.adv` with the `adv_min_coverage` rule copied from `liquidity_from_view`, and `DataView.instrument(sym).is_shortable`, where a `DataError` means not shortable.
- The fund's current book is `w0 = Σ_p book_p`. The caller passes every pod that holds positions.

### R17 Out of scope (Rule 2.4) → Backlog or later stages
- Kelly cap, cost hurdle, stops, `stop_level` and the hedging overlay (`hedges`): Stage 43.
- VaR, CVaR, stress, concentration and risk-budget usage checks: Stages 44/46.
- CIO budgets: Stage 49.
- Order-level ADV: Stage 50.
- Fill allocation: Stages 50/52.
- Audit events: Stage 55.
- Alert channels: Stage 62.
- Risk-model bias / VRA (R8): Backlog.
- Market impact in the objective (R5): Backlog → 51.
- ETF sector look-through (R10): Backlog.
- Exact minimum position (R12): Backlog, low.
- Calibrating `max_turnover` and `cost_aversion` walk-forward: Backlog → 54 (in-sample only, Rule 8.3).

### R18 Docs
- A new `docs/optimizer.md` documents:
  - the maths (R3, R8, R9);
  - units;
  - the constraint families;
  - hard vs soft and the relaxation order;
  - the status meanings;
  - the inputs and builders;
  - what is left to later stages.
- `docs/black-litterman.md` is updated where it leaves the covariance and per-pod μ choices to Stage 42.
- A docs test pins the page's headings, as Stage 41's test pins `docs/black-litterman.md`'s.

### R19 New limits and config
- `limits.yaml` / `LimitsConfig`:
  - `max_turnover: 1.00`: one-way turnover cap per optimisation, a fraction of NAV, bounds (0, 10];
  - `min_position: 0.0025`: the brief's dust size, bounds [0, 1). A validator requires `min_position < min(max_single_long, max_single_short)`.
- **Why 1.00 (judgement, not tuned on data):**
  - it is half the maximum gross per run, so a full build from cash takes at least 2 runs and a full-book reversal (4.0) at least 4;
  - it is well above Stage 49's IC review trigger (turnover > 15% NAV a day), so that trigger stays reachable;
  - a weekly rebalance of the three view pods (1.5 gross) does not hit it;
  - it is relaxed first when infeasible, so it never blocks a forced risk cut.
  - Calibration → Backlog 54.
- `LimitsConfig`'s docstring becomes "Every risk limit in spec §9, plus Stage 42's turnover and minimum-position limits (brief)".
- New `portfolio.optimizer` block (`OptimizerConfig`, frozen; `fund.yaml`, one comment per key):

  | Key | Default | Meaning |
  |---|---|---|
  | `solvers` | `[CLARABEL, SCS]` | Literal items, unique, non-empty |
  | `cost_aversion` | 1.0 | > 0 |
  | `borrow_aversion` | 1.0 | ≥ 0 |
  | `relaxation_order` | `[turnover, style]` | Literal items, unique; may be empty |
  | `vol_tolerance` | 0.005 | in (0, 0.1] |
  | `max_budget_passes` | 4 | int ≥ 1 |
  | `max_model_age_sessions` | 30 | int ≥ 1 |
  | `etf_sectors` | the 11 SPDRs | `AtlasConfig` cross-validator: every value is one of `quant.risk_model.factor_model.sectors` |

## Decisions — D1–D8
- **D1 Files:**
  - `src/atlas/portfolio/constraints.py`: the `ConstraintSet` builder, cvxpy groups, numpy check, active set. It does not import `optimizer.py`.
  - `src/atlas/portfolio/vol_target.py`:
    - `target_vol(config, risk_scalar)` and `effective_target(t, budgets_in_use)`;
    - `pod_vol_budgets(budgets, t)`;
    - `factor_form(model, symbols, periods)` → (X, L, √(P·d));
    - `ex_ante_vol(model, weights, *, config)`, which reuses `atlas.quant.risk_model.analytics.portfolio_risk(...).annual_vol` (Stage 20 hand-off: import risk numbers, do not re-implement);
    - `benchmark_betas(model, symbols, benchmark)` and `ex_ante_beta(...)`;
    - `implied_risk_aversion(dual, cap)`.
  - `src/atlas/portfolio/optimizer.py`:
    - `solve_mvo` (the single-level core: penalty or vol-cap form, solver chain, post-check);
    - `project`;
    - level 1 / level 2, `optimize`;
    - the builders `PodInput`, `MarketInputs`, `OptimizerResult`.
- **D2 Contract** in `core/types/portfolio.py` (R15): exports, round-trip sample, and `tests/unit/core/types/test_types_optimizer_report.py`.
- **D3 Config:**
  - limits keys (R19) in `config/limits.yaml` and `LimitsConfig`, with YAML equal to the defaults;
  - `OptimizerConfig` under `PortfolioConfig.optimizer`;
  - `tests/unit/portfolio/test_optimizer_config.py`, mirroring `test_black_litterman_config.py`: defaults, shipped == defaults, every key commented and the key set == `model_fields`, bounds, override and env.
- **D4 Dependencies:**
  - `cvxpy>=1.9`, `clarabel>=0.11` and `scs>=3.2` go in `[project].dependencies`. The latter two are named explicitly because `solvers` names them; it guards against a future cvxpy dropping them.
  - The pyproject comment block names Stage 42.
  - `uv.lock` is updated.
  - `tests/unit/test_dependency_floors.py::test_cvxpy_and_solvers_are_runtime_dependencies`.
  - mypy: cvxpy ships `py.typed`. Add a mypy override only if needed, with a comment.
- **D5 Tests:**
  - `tests/unit/portfolio/test_optimizer.py` is the brief's Verify file. It holds:
    - brief tasks 1–6 (closed forms, the binding case of each family, two-level, vol accuracy, relaxation order, timing);
    - the hypothesis acceptance test;
    - determinism.
  - `test_constraints.py` (numpy check / active set / builder) and `test_vol_target.py` (helpers).
  - A seeded synthetic world `tests/unit/portfolio/opt_world.py` provides:
    - `risk_model(n, sectors, styles, seed, etfs=("SPY", …))`, which builds a valid `RiskModel` with an SPY row, like `bl_world.py`;
    - builders for pods, ADV and shortability;
    - `world500()` for timing.
- **D6 Public API:**
  - `atlas.portfolio.__init__` exports, as a new `STAGE_42` set in `test_portfolio_package.py::test_public_api`:
    - `optimize`, `OptimizerResult`, `PodInput`, `MarketInputs`;
    - `pod_posteriors`, `pod_inputs`, `market_inputs`;
    - `solve_mvo`, `project`;
    - `ConstraintSet`, `build_constraint_set`, `cvxpy_constraints`, `check_constraints`, `active_constraints`;
    - `target_vol`, `effective_target`, `pod_vol_budgets`, `ex_ante_vol`, `ex_ante_beta`, `benchmark_betas`.
  - Every public callable has a docstring with units. The module docstrings have `**Units.**` and `**The maths**` sections (the existing docstring test pattern).
- **D7 Typing:** the three modules are fully annotated (no untyped defs) and pass `mypy src/atlas` under the project config, so that Stage 44's strict `atlas.risk` can call them.
- **D8 Quality evidence, Stage 41's bar:**
  - coverage 100% line and branch for the three modules plus the new config and contract code, or each excluded line justified;
  - mutation testing (mutmut 3.8.1, scratch copy) of the three modules, every survivor killed by a new test or classified equivalent with a reason;
  - a real-lake smoke run (Task 14).

## Tasks
Executor, in order, test-first (red → green → refactor). One `worklog.md` entry per task, giving the role, the chat, the tests added, and the red and green runs. Commit at each task boundary as `stage-42 (part k): task n — <what>`, after reviewing the staged diff. Push at the checkpoints marked ⇧ (`allowed_domains: github.com`) and check CI on the full SHA (Rule 6A.7). Ask the orchestrator instead of guessing.

### Task 0 — Gate and stage folder (done by the executor) ✓ when recorded
### Task 0b — Records
- [ ] Commit this `plan.md` (the orchestrator's file).
- [ ] Add the Decisions-log rows (§ Decisions-log rows) to `PROGRESS.md`.
- [ ] Commit `stage-42 (part 1): plan v2, decisions`. ⇧ Push the branch.

### Task 1 — Dependencies (D4)
- [ ] Red: `test_cvxpy_and_solvers_are_runtime_dependencies`.
- [ ] Add the dependencies; `UV_CACHE_DIR=… uv lock` and `uv sync --group dev` (`allowed_domains`: pypi.org, files.pythonhosted.org).
- [ ] Green. Record the resolved versions of cvxpy, clarabel, scs, osqp, numpy and scipy, and confirm that numpy and scipy did not move. If they did, ask the orchestrator before going on.
- [ ] `uv run python -c "import cvxpy; print(cvxpy.installed_solvers())"` lists CLARABEL and SCS.
- [ ] `uv run mypy src/atlas` is still clean.

### Task 2 — Config (R19, D3)
- [ ] Red, then green:
  - `LimitsConfig.max_turnover` and `min_position`, with the validator;
  - YAML with comments;
  - the `LimitsConfig` docstring.
- [ ] Red, then green: `OptimizerConfig`, `PortfolioConfig.optimizer`, the fund.yaml block, and the `AtlasConfig` cross-validator for `etf_sectors`.
- [ ] Existing config tests stay green: `test_every_config_key_is_written_in_yaml`, `test_every_yaml_key_has_a_comment`, `test_repo_backtest_profile_fully_populated`.

### Task 3 — Contract (R15, D2)
- [ ] Red, then green: `OptimizerStatus`, `Relaxation`, `OptimizerReport`, each validator with its message, a JSON round-trip, immutability, exports, and the `SAMPLES` entry.

### Task 4 — `vol_target.py` (R1, R8)
- [ ] Each helper is tested on hand-computed cases:
  - `factor_form` reproduces `P·model.cov()` to 1e-12;
  - `ex_ante_vol` equals `portfolio_risk(...).annual_vol` and `√(wᵀΣw)`;
  - `benchmark_betas` equals `Σ_{i,SPY}/Σ_{SPY,SPY}` computed from `model.cov()`, and SPY's own beta is 1;
  - a missing SPY raises `DataError`;
  - `target_vol`: the scalar is bounded, and 0.2 or 1.1 raises;
  - `effective_target` = t·√B;
  - `pod_vol_budgets` = √b·t, and the squares sum to B·t².

### Task 5 — Single-level MVO and closed forms (brief task 1; R3, R6) ⇧
- [ ] `solve_mvo(mu, cs, *, vol_cap=None, risk_aversion=0.0, w0, costs, borrow, solvers)`:
  - returns the weights, cvxpy status, solver used, λ_eff and the duals;
  - post-check against the true limits;
  - the solver chain.
- [ ] Tests:
  - (a) unconstrained penalty form = `Σ⁻¹μ/(2λ)` to 1e-6;
  - (b) unconstrained vol-cap form = `σ_cap Σ⁻¹μ / √(μᵀΣ⁻¹μ)` to 1e-6, with `λ_eff` = `√(μᵀΣ⁻¹μ)/(2σ_cap)` to 1e-6;
  - (c) equivalence with basic constraints (gross and net binding): the penalty form at λ_eff reproduces the vol-cap solution to 1e-6;
  - (d) μ = 0 with w0 = 0 gives w = 0;
  - (e) the cost dead-band: a name whose |μ| is below its amortised cost does not trade (`κ_i·c > |μ_i|` ⇒ w_i = w0_i);
  - (f) borrow charges only shorts: a long-only problem's solution does not change with the borrow rate;
  - (g) the solver chain:
    - a monkeypatched failing first solver (`SolverError`, then a non-optimal status, then a failed post-check) falls back to SCS and reports it;
    - all failing returns a failure marker (no exception);
  - (h) determinism: two calls are bit-identical.

### Task 6 — Constraint families, each test-first (brief task 2; R10)
- [ ] For **each** family, a constructed case where it **must bind**: gross, net_min, net_max, beta_min, beta_max, single_long, single_short, sector, style, adv (incl. no-ADV shrink-only), shortable (incl. unknown name), turnover, vol, pinned. For each, assert that:
  - the unconstrained solution breaches it;
  - the optimiser's solution sits on the limit (within `_BIND_TOL`);
  - the family is named in the active set;
  - no other limit is breached.
- [ ] `check_constraints` returns one `Breach` per breached limit, with the right `limit`, `value` and `threshold`, and none for a feasible book.
- [ ] `active_constraints` agrees with hand-built cases.
- [ ] The builder:
  - sorts the symbols;
  - maps ETF sectors;
  - leaves non-sector ETFs unclassified;
  - raises `DataError` without SPY;
  - gives NaN ADV the shrink-only bound;
  - treats a name missing from `shortable` as not shortable.

### Task 7 — Vol targeting accuracy (brief task 4; R8)
- [ ] For targets 10%, 5% and 2.5% (risk scalar 1, 0.5, 0.25): one pod with budget 1 ⇒ `|σ/t − 1| ≤ 0.005` (in fact ~1e-6), on a 50-name world with active caps that do not stop the target.
- [ ] The multi-pod cases (correlated, uncorrelated, negatively correlated, k > 1) hit `t_eff` within 0.005, and k is reported.
- [ ] An idle pod's budget stays unused: `t_eff = t·√B`.
- [ ] A capped case (gross binding before the target): σ < t, and the report names `gross` and does not scale up.

### Task 8 — Two-level allocation and netting (brief task 3; R7, R9) ⇧
- [ ] Level 1:
  - view pods at their budgets;
  - the mandate's `max_gross` binds a views-only pod;
  - `max_weight` and the side flags hold;
  - a `prior_only` pod keeps its book minus its exits;
  - dropped views are closed;
  - unmodelled names are closed;
  - weight pods scale down only;
  - `no_proposal` keeps the book;
  - a level-1 solver failure keeps that pod (alert) and the rest proceeds.
- [ ] Level 2:
  - the shrink-only box (no new names, no flips, |w_i| ≤ |s_i|);
  - two pods long and short the same name net correctly;
  - a fund cap breached by the pod sum (e.g. sector, beta) is fixed with the least tracking error: compare with a brute-force check on a 3-name case;
  - `pod_targets` sum to the fund book (1e-12) and keep each pod's mandate.
- [ ] `project()` without the box: projects a breaching book onto the constraint set (Stage 44's use).

### Task 9 — Infeasibility and the relaxation order (brief task 5; R11)
- [ ] (a) Turnover-only infeasible:
  - w0 has gross 2.5 > 2.0 after a market move, and `max_turnover` = 0.1;
  - result `RELAXED`, with exactly one relaxation `turnover` whose `relaxed_to` equals the analytic minimum turnover needed (+ margin, within 1e-5);
  - the output meets the gross cap.
- [ ] (b) Style needed:
  - `net_min` = 0.3, every name with momentum z ≥ 1, style cap 0.1, w0 = 0;
  - phase 1 with turnover alone is infeasible, so style is relaxed to the minimum (analytic, within 1e-5);
  - turnover is not listed, because its slack is 0.
- [ ] (c) Both are needed, and the order is respected: style is relaxed only by what turnover could not absorb.
- [ ] (d) Hard-infeasible (e.g. `net_max` = −0.05 with every name unshortable):
  - `KEPT_BOOK`;
  - the target equals w0 exactly;
  - `alerts` non-empty;
  - the `optimizer.kept_book` error log is emitted (capture structlog).
- [ ] (e) `relaxation_order: []` makes (a) `KEPT_BOOK`.
- [ ] (f) All solvers failing at level 2 gives `KEPT_BOOK` with an alert.
- [ ] (g) No path raises for an infeasible problem.

### Task 10 — Dust (R12)
- [ ] A name whose target is below `min_position` is dropped, and the book is re-solved and still meets every cap and the vol cap.
- [ ] A held name trimmed below dust is sold out.
- [ ] The loop ends.
- [ ] The dropped names are in `dust`.
- [ ] `min_position = 0` disables the loop.

### Task 11 — Acceptance: random problems (hypothesis; brief acceptance)
- [ ] A composite strategy builds random problems:
  - 5–40 stocks plus SPY and 0–3 sector ETFs;
  - 2–4 sectors and 2–3 styles;
  - random μ, w0 (sometimes breaching caps), ADV (some NaN) and shortability (some false);
  - 1–3 view pods (some `prior_only`) and 0–2 weight pods;
  - random budgets summing to ≤ 1;
  - `risk_scalar` in [0.25, 1];
  - random valid limits, sometimes `net_min > 0` / `net_max < 0` to force infeasibility.
- [ ] Property: `optimize` never raises for valid inputs.
  - If the status is `optimal` or `relaxed`, `check_constraints` finds no breach at the true limits, or at `relaxed_to` for relaxed families, within 1e-9. The checks:
    - vol ≤ t_eff·(1 + 1e-9);
    - every nonzero |w| ≥ `min_position`;
    - the shrink-only box holds;
    - Σ `pod_targets` = weights;
    - each `pod_books` entry meets its pod gross and its pod vol ≤ k·σ_p·(1 + 1e-9);
    - the report's vol, beta, gross, net and turnover equal recomputed values (1e-9).
  - If the status is `kept_book`, the target is w0 and the alerts are non-empty.
- [ ] Settings: `@settings(derandomize=True, deadline=None, max_examples=150, suppress_health_check=[HealthCheck.too_slow])`. If the run time exceeds ~60 s, ask the orchestrator before lowering `max_examples`.

### Task 12 — Performance (brief task 6) ⇧
- [ ] `world500()`:
  - 500 stocks plus SPY and the 11 sector ETFs, K = 20 (market, 11 sectors, 8 styles);
  - pods: Systematic views on 200 names, Fundamental on 60, Macro on 12 ETFs, Stat-Arb weights on 120 names (60 pairs), Event weights on 40; overlapping names;
  - a random w0 of gross ~1.5.
- [ ] `@pytest.mark.timing def test_optimize_500_names_under_3s`:
  - one warm-up call (cvxpy's import and first compile);
  - then `time.perf_counter` around one full `optimize` (level 1 with every k pass, level 2, dust);
  - assert < 3.0 s;
  - also print the time.
- [ ] Register it in `tests/unit/test_toolchain.py::TIMING_TESTS`.
- [ ] Record the time in the worklog.

### Task 13 — Builders, package API and docs (R16, R18, D6)
- [ ] `pod_posteriors` against `bl_world`: equal to calling `expected_returns` with that pod's proposal; weight pods skipped.
- [ ] `pod_inputs` maps:
  - views → μ, horizons, prior_only, dropped;
  - weights;
  - no proposal;
  - budgets from config or the override.
- [ ] `market_inputs` with a fake `DataView`:
  - the coverage rule;
  - `DataError` ⇒ not shortable.
- [ ] Exports and `test_public_api` `STAGE_42`.
- [ ] Docstrings.
- [ ] `docs/optimizer.md` plus its headings test.
- [ ] `docs/black-litterman.md` updates.

### Task 14 — Real-lake smoke run (in-sample, read-only) ⇧
- **Lake:** the main lake (`ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`), read-only. Nothing is written there; any write goes to `$TMPDIR`. Check and record this.
- **Days:** 2021-06-07 and 2020-03-23 (Stage 41's smoke days, both in-sample).
- **Inputs**, reusing `../stage-41-black-litterman/artifacts/smoke_run.py` where possible:
  - the risk model `RiskModelStore(lake, cfg).read_snapshot(day)`, not None, with SPY in its ETFs (assert);
  - `market` = `style_inputs(view)`;
  - the regime's `risk_scalar` from the `RegimeStore` (or `regime_at`; record which);
  - ADV and shortability through `market_inputs`;
  - NAV = `fund.initial_capital`;
  - pods:
    - real Systematic (deterministic);
    - the recorded Global Macro proposal (Stage 40 artifacts);
    - the synthetic Fundamental views of Stage 41 Task 8, labelled synthetic;
    - real Stat-Arb, if it runs without an LLM, otherwise synthetic pairs labelled synthetic (ask the orchestrator if unsure);
    - Event-Driven as synthetic weights (20 names at ±0.5–1.5%), labelled synthetic;
  - w0: empty on the first run. Then a second run on the same day, with w0 = the first run's book shifted by a ±20% random multiplicative shock (seeded), to exercise turnover and caps.
- **Pre-registered checks.** If any fails, stop and ask the orchestrator before changing anything.
  - C1: the status is `optimal` or `relaxed`, and `check_constraints` finds no breach.
  - C2: σ ≤ t_eff·(1 + 1e-9), and either `|σ/t_eff − 1| ≤ 0.005` or `binding_constraints` names a cap other than `vol`.
  - C3: the ex-ante beta to SPY lies in [−0.10, 0.30].
  - C4: one `optimize` call takes < 3 s (data loading excluded).
  - C5: two identical calls are bit-identical.
  - C6: Σ `pod_targets` = weights within 1e-12, and the shrink-only box holds.
- **Report only:**
  - N names per pod and in total;
  - pod vols, k, λ_eff, B and t_eff;
  - binding constraints, relaxations and dust;
  - gross, net, beta and turnover;
  - sector nets and style exposures;
  - the share of each pod's level-1 gross kept after netting;
  - timing.
- **Output** goes to `artifacts/smoke/report.txt` and `summary.json`. It is in-sample and not a performance claim.

### Task 15 — Coverage and mutation (D8)
- [ ] Coverage: 100% line and branch on `constraints.py`, `vol_target.py`, `optimizer.py` and the new config and contract code, using `--cov=src/atlas/portfolio` path form. Output goes to `artifacts/coverage/`.
- [ ] Mutation: mutmut 3.8.1 on a `git archive HEAD` scratch copy, following Stage 41's `artifacts/mutation/run.sh`, with `pytest_add_cli_args_test_selection` limited to the stage's test files.
  - Re-run every survivor in a plain process and classify it as killed by a new test or equivalent with a reason.
  - Write the summary in `artifacts/mutation/mutation-summary.md`.
  - Never run checks while mutation runs.

### Task 16 — Verification and records, then report ⇧
- [ ] Run the brief's Verify `uv run pytest tests/unit/portfolio/test_optimizer.py -q`, then `uv run pytest -q`, `make check` and `make test-integration`. Raw outputs go to `artifacts/`; read the exit lines.
- [ ] Write `verification.md` with the Verification evidence block and each acceptance criterion with its evidence.
- [ ] Update the `PROGRESS.md` handoff note, keeping the stage `IN PROGRESS`.
- [ ] Add the Backlog rows.
- [ ] Commit, push, and check CI.
- [ ] Report to the orchestrator.

### After Task 16 (orchestrator decides; roles act)
- The orchestrator starts the auditor (Sonnet 5.5, `high`).
- On `FAIL`, the fixes go to the executor test-first and the auditor re-audits.
- On `PASS`, the orchestrator decides `DONE`. The executor then:
  - ticks the box and commits `stage-42: Portfolio optimizer (cvxpy)`;
  - fast-forwards `main` through the Terminal panel;
  - re-runs `uv run pytest -q` and `make check` on the merged result;
  - pushes both refs and checks CI;
  - records the hashes.

## Decisions-log rows (for Task 0b)
One row each, dated 2026-12-17, stage 42:
- Readings R2, R3/R6 (one row: vol-cap λ calibration and the solver chain), R4, R7 (pod-alone posteriors; Backlog D11 → 42 decided), R8 (variance-share budgets, t_eff, k), R9 (shrink-only tracking-error netting), R10 (beta to SPY from the risk model; ETF sectors; position-only ADV cap; unknown ⇒ not shortable), R11 (hard/soft and minimal lexicographic relaxation), R12 (dust heuristic), R19 (the new limits and their values).
- Collisions: none.

## Backlog rows (for Task 16)
- (Stage 42 R8 → 54/checkpoint) The risk-model bias / volatility-regime adjustment: evidence, mitigations and the proposed USE4-style VRA. Impact: medium-high in stressed years.
- (R5 → 51) Market impact in the optimiser's objective.
- (R10) ETF sector look-through for broad ETFs.
- (R12) An exact minimum position (MISOCP) if a solver becomes available. Impact: low.
- (R19 → 54) Calibrating `max_turnover` and `cost_aversion` walk-forward, in-sample only.
