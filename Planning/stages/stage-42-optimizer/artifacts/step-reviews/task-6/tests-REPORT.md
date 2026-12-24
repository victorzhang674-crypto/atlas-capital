# Task 6 test review (key "tests")

Base: export of commit 0d7a4f3. All runs in copies under this folder. `python harness.py <faults> <out.json>`, `run_ast.py`, `confirm.py`, `effect.py`, `oracle_gap.py`; raw output in `raw/`.
The code was CORRECT in every candidate test (`test_extra.py`, 37 passed on the unmodified base): every finding is a test gap, not a bug.

## Counts
- Hand-written faults: 223 valid (197 + 26; one no-op left out): 160 killed, 63 survived. Of the 63: 47 shown not equivalent by a test in `test_extra.py` that passes on base and fails on the fault; 16 not killed by it (reasons below).
- Automatic single-operator mutants of `optimizer.py` and `restrict`: 218 valid (4 did not compile): 189 killed, 29 survived; 5 shown not equivalent (same gaps as the hand-written ones); of the other 24, one is a real nit (L241: lambda in (0, 1] refused; only lambda = 5 is tested), the rest are equivalent or on a measure-zero edge.
- Survivors run for hand faults of `optimizer.py`: test_optimizer.py + test_constraints.py (+ test_optimizer_config.py for defaults). faults2 and the automatic pass ran test_optimizer.py only for optimizer.py (test_constraints.py does not import it).

## Map: items and decisions -> tests (tests/unit/portfolio/test_optimizer.py unless said)
| Item | Test(s) | Verdict |
|---|---|---|
| (a) | `test_a_...` | as written: rtol 1e-6 elementwise, active set () |
| (b) | `test_b_the_cap_form...`, `test_b_the_vol_cap_is_a_scalar_cone...` | as written with decision 13; active set ("vol",) |
| (c) | `test_c_...` | as written; active sets of both books |
| (d), (d') | `test_d_no_alpha...`, `test_d_two_identical...` + `test_d_the_tie_break_weighs...` | as written ((d') alone cannot see the tie-break; the added test does) |
| (e), (e') | three `test_e_*` | as written. One-sided: no equality mu - 2 lam Sw = +-c for TRADED names |
| (f) | two `test_f_*` | as written, but NO active-set assertion; the size of the borrow charge and a held short are not tested |
| (g) | `test_g_...` | values as in decision 13, but NO active-set assertion |
| (h) | `test_h_*` | as written; see findings on known points and on near-limit books |
| (i) | `test_i_*` | as written; OSQP is never solved with costs or borrow except in the determinism test |
| (j) | `test_j_*`, test_constraints `test_a_pinned_held_name_uses_up_turnover` | zeros and exact LONG values; the book of the names that are NOT pinned is never checked; short side missing |
| (k) | `test_k_...` per solver | as written |
| (l) | `test_l_...` 20 cases | as written; gaps: infinite borrow / tie_break, tolerance >= 1, cap in (0, 1e-9], ONE negative cost |
| D1 | `test_a_fund_level_set_waits...` | ok |
| D2 | test_constraints `test_restrict_*` | ok, except long and short caps are equal in the fixture |
| D3 | `solve()` helper recomputes vol and objective on the dense covariance to 1e-12 | ok; `frozen` untested |
| D4 | `test_l`, `test_j_every_name_pinned...` | ok; lambda of the all-pinned penalty form untested |
| D5 | generic chain exercised only through solve_mvo | ok for Task 6 |
| D6 | `test_h_a_known_point...`, `test_h_a_true_infeasibility...` | partly: see finding |
| D7 | `clean` tests | partly: order and mirror side |
| D8 | `test_i_osqp_*` | ok |
| D9, D10 | `test_*_receives_its_settings` | ok; OSQP `time_limit` not asserted |
| D11 | `solve()` -> `oracle_for` | partly: the Oracle is given only gross, vol, w0; no mandate side, max_weight, shrink-only, box, NaN ADV (raw/oracle_gap.txt); lines 771, 813, 828 bypass the helper |
| D12 | worklog | done |
| D13 | (b), (g) | ok; the literals are the test's own (M, 252), not the module's |

## Size of the effect (raw/effect.txt)

```
pins misaligned: outcome solved max|dw| 0.1852 alpha 0.01626 vs 0.00631
positional mu: solved max|dw| 0.2161 alpha 0.01850 vs 0.01651
borrow doubled solved max|dw| 0.0028 objective 0.017726 vs 0.017718
borrow on new shorts only solved max|dw| 0.0063 objective 0.017726 vs 0.017696
osqp ignores costs and borrow: solved max|dw| 0.0446 objective 0.010763 vs 0.010065
```

## Oracle gap (raw/oracle_gap.txt)
```
long-only pod, short book  oracle: {}  check: ['box:S000']
shrink-only pod, grown/flipped oracle: {}  check: ['box:S000', 'box:S001']
boxed, below box oracle: {}  check: ['box:S000']
max_weight 5%, 20% name oracle: {}  check: ['single_long:S000']
NaN ADV name held oracle: {}  check: ['adv:S001']
```

## Hygiene
No clock, network or unseeded randomness. test_optimizer.py + test_constraints.py: 274 passed in file order, reversed and in two shuffled orders, with `-W error`. No skip or xfail. pytest-randomly is not installed (own ordering plugin, `plug/`).

## Surviving hand-written faults

### K03 tie break const 1e-3
constant not used until Task 8 (`optimize`); Task 8 must pin its value and that it is passed on
```
- _TIE_BREAK = 1e-6
+ _TIE_BREAK = 1e-3
```
### K12 osqp polishing key removed
equivalent: cvxpy sets polishing on every new OSQP setup (worklog says the same)
```
- "polishing": True,  # OSQP 1.x's name for `polish`
+ 
```
### K14 osqp interval removed
equivalent: 50 is OSQP 1.1.3's own default
```
- "adaptive_rho_interval": 50,
+ 
```
### K17 osqp max solves 100000
value is a free choice; the bound itself is tested with a patched 3
```
- _OSQP_MAX_SOLVES = 100
+ _OSQP_MAX_SOLVES = 100_000
```
### R02 swallows every exception
Needs a test. Killed by: test_x14_other_exceptions_propagate (`test_extra.py`)
```
- except cp.error.SolverError:
+ except Exception:
```
### R03 inaccurate reported as optimal
Needs a test. Killed by: test_x15_the_status_is_passed_on (`test_extra.py`)
```
- return str(problem.status)
+ return str(problem.status).replace("_inaccurate", "")
```
### R04 warm_start False
equivalent: only the start point changes
```
- problem.solve(solver=solver, **
+ problem.solve(solver=solver, warm_start=False, **
```
### M02 known point tol 1e-7
Needs a test. Killed by: test_x25_known_point_tolerance (`test_extra.py`)
```
- c.value(1e-9)
+ c.value(1e-7)
```
### M04 last constraint not looked at
Needs a test. Killed by: test_x08_a_book_over_the_vol_cap_is_not_a_known_point (`test_extra.py`)
```
- for c in problem.constraints)
+ for c in problem.constraints[:-1])
```
### N02 any finite
Needs a test. Killed by: test_x11_one_nan_is_enough (`test_extra.py`)
```
- return array if np.isfinite(array).all() else None
+ return array if np.isfinite(array).any() else None
```
### C05 zero snap: upper > 0
Needs a test. Killed by: test_x05_shrink_only_shorts_come_back_exactly (`test_extra.py`)
```
- (lower <= 0.0) & (upper >= 0.0)
+ (lower <= 0.0) & (upper > 0.0)
```
### C07 zero snap: no upper test
Needs a test. Killed by: test_x06_clean_mirror_and_order (`test_extra.py`)
```
- (lower <= 0.0) & (upper >= 0.0)
+ (lower <= 0.0)
```
### C08 ref snap: lower < ref
Needs a test. Killed by: test_x05_shrink_only_shorts_come_back_exactly, test_x06_clean_mirror_and_order (`test_extra.py`)
```
- (lower <= reference)
+ (lower < reference)
```
### C12 reference before zero
Needs a test. Killed by: test_x06_clean_mirror_and_order (`test_extra.py`)
```
- snapped[(np.abs(snapped) <= _SNAP_TOL) & (lower <= 0.0) & (upper >= 0.0)] = 0.0
    near = (np.abs(snapped - reference) <= _SNAP_TOL) & (lower <= reference) & (reference <= upper)
    snapped[near] = reference[near]
+ near = (np.abs(snapped - reference) <= _SNAP_TOL) & (lower <= reference) & (reference <= upper)
    snapped[near] = reference[near]
    snapped[(np.abs(snapped) <= _SNAP_TOL) & (lower <= 0.0) & (upper >= 0.0)] = 0.0
```
### H05 infeasible_inaccurate final
Needs a test. Killed by: test_x09_only_infeasible_is_an_answer (`test_extra.py`)
```
- elif status == cp.INFEASIBLE and
+ elif status in (cp.INFEASIBLE, cp.INFEASIBLE_INACCURATE) and
```
### H06 unbounded final as infeasible
Needs a test. Killed by: test_x09_only_infeasible_is_an_answer (`test_extra.py`)
```
- elif status == cp.INFEASIBLE and
+ elif status in (cp.INFEASIBLE, cp.UNBOUNDED) and
```
### H07 breaches not logged
Needs a test. Killed by: test_x12_a_book_a_hair_over_the_vol_cap_is_refused_and_named (`test_extra.py`)
```
- breaches=[b.limit for b in breaches]
+ breaches=[]
```
### H12 failed after one infeasible -> infeasible
Needs a test. Killed by: test_x10_a_false_infeasible_then_failures_is_solver_failed (`test_extra.py`)
```
- return _ChainResult("solver_failed", None, None, tuple(attempts))
+ return _ChainResult("infeasible" if any("infeasible" in a for a in attempts) else "solver_failed", None, None, tuple(attempts))
```
### P01 positional, not by symbol
Needs a test. Killed by: test_x01_mu_and_costs_are_read_by_symbol, test_x02_extra_names_in_mu_are_ignored (`test_extra.py`)
```
- out = values.reindex(list(symbols)).to_numpy(dtype="float64")
+ out = values.to_numpy(dtype="float64")[: len(symbols)]
```
### P02 duplicates accepted
equivalent: `reindex` raises 'cannot reindex on an axis with duplicate labels'
```
- if values.index.has_duplicates:
+ if False:
```
### P06 extra names refused
Needs a test. Killed by: test_x02_extra_names_in_mu_are_ignored (`test_extra.py`)
```
- missing = sorted(set(symbols) - set(values.index))
+ missing = sorted(set(symbols) ^ set(values.index))
```
### V02 cap <= 0 only
Needs a test. Killed by: test_x19_more_bad_inputs (`test_extra.py`)
```
- cs.vol_cap <= _ZERO_TOL
+ cs.vol_cap <= 0
```
### V05 borrow inf
Needs a test. Killed by: test_x19_more_bad_inputs (`test_extra.py`)
```
- math.isfinite(borrow) and borrow >= 0
+ borrow >= 0
```
### V07 tie break inf
Needs a test. Killed by: test_x19_more_bad_inputs (`test_extra.py`)
```
- math.isfinite(tie_break) and tie_break >= 0
+ tie_break >= 0
```
### V08 vol tolerance >= 1
Needs a test. Killed by: test_x19_more_bad_inputs (`test_extra.py`)
```
- math.isfinite(vol_tolerance) and 0 < vol_tolerance < 1
+ 0 < vol_tolerance
```
### V14 all costs negative
Needs a test. Killed by: test_x19_more_bad_inputs (`test_extra.py`)
```
- (costs_all < 0).any()
+ (costs_all < 0).all()
```
### D02 default solvers hard-coded same
same value today
```
- solvers: Sequence[str] = _DEFAULTS.solvers
+ solvers: Sequence[str] = ("CLARABEL", "SCS", "OSQP")
```
### D04 default vol tolerance 0.001
Needs a test. Killed by: test_x17_the_defaults_are_the_configs (`test_extra.py`)
```
- vol_tolerance: float = _DEFAULTS.vol_tolerance
+ vol_tolerance: float = 0.001
```
### Z03 any fixed box pinned
not reachable: no builder makes a box {x != 0} (would raise in `restrict`)
```
- if low == high == 0.0
+ if low == high
```
### Z04 pinned silently cut to known names
NOT equivalent, nit: solve_mvo with an unknown pinned name must raise; `restrict` alone is tested
```
- restrict(cs, pinned | closed)
+ restrict(cs, (pinned & set(cs.symbols)) | closed)
```
### Z06 post-check on the free set only
equivalent: pinned names are 0 and their boxes contain 0, so both sets give the same checks
```
- return check_constraints(full(book), cs)
+ return check_constraints(pd.Series(book, index=list(free.symbols)), free)
```
### Z08 all pinned: lambda 0
Needs a test. Killed by: test_x20_all_pinned_penalty_form_reports_its_lambda (`test_extra.py`)
```
- lam = risk_aversion if risk_aversion is not None else 0.0
        return
+ lam = 0.0
        return
```
### J10 borrow doubled
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- out - borrow * cp.sum(
+ out - 2 * borrow * cp.sum(
```
### J11 borrow 20% low
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- out - borrow * cp.sum(
+ out - 0.8 * borrow * cp.sum(
```
### X02 conic drops single_long
Needs a test. Killed by: test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- families = cvxpy_constraints(w, free)
+ families = {k: v for k, v in cvxpy_constraints(w, free).items() if k != 'single_long'}
```
### X03 conic drops single_short
Needs a test. Killed by: test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- families = cvxpy_constraints(w, free)
+ families = {k: v for k, v in cvxpy_constraints(w, free).items() if k != 'single_short'}
```
### X04 conic drops adv
Needs a test. Killed by: test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- families = cvxpy_constraints(w, free)
+ families = {k: v for k, v in cvxpy_constraints(w, free).items() if k != 'adv'}
```
### Q02 osqp drops single names too
Needs a test. Killed by: test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- drop=frozenset({"vol"})
+ drop=frozenset({"vol", "single_long", "single_short"})
```
### Q03 osqp drops adv too
Needs a test. Killed by: test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- drop=frozenset({"vol"})
+ drop=frozenset({"vol", "adv"})
```
### Q05 osqp feasible_at False
Needs a test. Killed by: test_x10_a_false_infeasible_then_failures_is_solver_failed (`test_extra.py`)
```
- return _meets(problem, w, point)
+ return False
```
### Q08 osqp slack test at the true cap
equivalent within the 1e-6 margin
```
- form.vol(x) <= cap_used:
+ form.vol(x) <= free.vol_cap:
```
### Q14 osqp starts at 1e3
equivalent: only the start of the bracket
```
- value, solves = 1.0, 1
+ value, solves = 1000.0, 1
```
### Q16 osqp arithmetic mean
equivalent: only the number of solves
```
- math.sqrt(low * high)
+ 0.5 * (low + high)
```
### Q25 osqp lambda 0 book ignores tie break
equivalent: a 1e-6 penalty at lambda 0
```
- status, x = at(0.0)
+ status, x = at(1e-6)
```
### A03 only w0 is a known point
Needs a test. Killed by: test_x07_zero_is_a_known_point_when_the_book_breaches (`test_extra.py`)
```
- (np.zeros(len(free.symbols)), np.array(free.w0)),
+ (np.array(free.w0),),
```
### A06 zero rule within 1e-3
Needs a test. Killed by: test_x22_lambda_is_zero_only_below_the_binding_tolerance (`test_extra.py`)
```
- 1.0 - _BIND_TOL
+ 1.0 - 1e-3
```
### A07 zero rule within 1e-1
Needs a test. Killed by: test_x22_lambda_is_zero_only_below_the_binding_tolerance (`test_extra.py`)
```
- 1.0 - _BIND_TOL
+ 1.0 - 1e-1
```
### A08 zero rule at 1e-9
Needs a test. Killed by: test_x22_lambda_is_zero_only_below_the_binding_tolerance (`test_extra.py`)
```
- 1.0 - _BIND_TOL
+ 1.0 - 1e-9
```
### T14 single_short from single_long
Needs a test. Killed by: test_x18_restrict_keeps_long_and_short_caps_apart, test_x24_name_caps_bind_in_a_solve (`test_extra.py`)
```
- single_short=cut_if_set(cs.single_short)
+ single_short=cut_if_set(cs.single_long)
```
### G01 mu and costs of the wrong names when some are pinned
Needs a test. Killed by: test_x03_pinned_solve_is_the_solve_of_the_remaining_names (`test_extra.py`)
```
- mu_free, costs_free = mu_all[keep], costs_all[keep]
+ mu_free, costs_free = mu_all[: int(keep.sum())], costs_all[: int(keep.sum())]
```
### G02 mu only
Needs a test. Killed by: test_x03_pinned_solve_is_the_solve_of_the_remaining_names (`test_extra.py`)
```
- mu_free, costs_free = mu_all[keep], costs_all[keep]
+ mu_free, costs_free = mu_all[: int(keep.sum())], costs_all[keep]
```
### G03 costs only
Needs a test. Killed by: test_x03_pinned_solve_is_the_solve_of_the_remaining_names (`test_extra.py`)
```
- mu_free, costs_free = mu_all[keep], costs_all[keep]
+ mu_free, costs_free = mu_all[keep], costs_all[: int(keep.sum())]
```
### G05 borrow on new shorts only
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- cp.sum(cp.pos(-w))
+ cp.sum(cp.pos(-(w - free.w0)))
```
### G06 borrow on the short trade beyond a held short
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- cp.sum(cp.pos(-w))
+ cp.sum(cp.pos(-(w - np.minimum(free.w0, 0.0))))
```
### G08 MVOSolution not frozen
Needs a test. Killed by: test_x21_the_solution_is_frozen (`test_extra.py`)
```
- @dataclass(frozen=True, eq=False)
class MVOSolution
+ @dataclass(eq=False)
class MVOSolution
```
### G13 cost of buying only half on sells
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- cp.multiply(costs_free, cp.abs(w - free.w0))
+ cp.multiply(costs_free, cp.pos(w - free.w0) + 0.9 * cp.pos(free.w0 - w))
```
### G15 osqp: tie break only
Needs a test. Killed by: test_x04_costs_and_borrow_closed_form_on_a_diagonal_model (`test_extra.py`)
```
- cp.Maximize(objective(w) - lam * variance(w))
+ cp.Maximize(mu_free @ w - (tie_break * cp.sum_squares(w - free.w0) if tie_break else 0) - lam * variance(w))
```
### G17 fund-level pinned names keep turnover offset out
no effect at pod level (no turnover cap); Task 7's pinned-held-name test must kill it
```
- free = restrict(cs, pinned | closed)
+ from dataclasses import replace as _r
    free = _r(restrict(cs, pinned | closed), turnover_offset=cs.turnover_offset)
```
### G18 conic: post-check tolerance: accept loosened
Needs a test. Killed by: test_x12_a_book_a_hair_over_the_vol_cap_is_refused_and_named, test_x13_a_single_name_breach_is_refused (`test_extra.py`)
```
- return check_constraints(full(book), cs)
+ return tuple(b for b in check_constraints(full(book), cs) if abs(b.value - b.threshold) > 1e-5)
```
### G19 post-check ignores vol
Needs a test. Killed by: test_x12_a_book_a_hair_over_the_vol_cap_is_refused_and_named (`test_extra.py`)
```
- return check_constraints(full(book), cs)
+ return tuple(b for b in check_constraints(full(book), cs) if b.limit != 'vol')
```
### G20 post-check ignores all but gross and vol
Needs a test. Killed by: test_x13_a_single_name_breach_is_refused (`test_extra.py`)
```
- return check_constraints(full(book), cs)
+ return tuple(b for b in check_constraints(full(book), cs) if b.limit in ('vol', 'gross'))
```
### G22 osqp with a time limit
Needs a test. Killed by: test_x16_osqp_has_no_time_limit (`test_extra.py`)
```
- "adaptive_rho_interval": 50,
+ "time_limit": 10.0,
    "adaptive_rho_interval": 50,
```
### G24 osqp lambda tie break dropped
INVALID FAULT (no-op), not counted
```
- cp.Maximize(objective(w) - lam * variance(w))
+ cp.Maximize(objective(w) + (tie_break * cp.sum_squares(w - free.w0) if False else 0) - lam * variance(w))
```
### G26 weights index without name
nit: index name, not in the spec
```
- pd.Index(cs.symbols, name="symbol")
+ pd.Index(cs.symbols)
```
## Killed hand-written faults

- **K01 snap tol 1e-6**: `'_SNAP_TOL = 1e-7'` -> `'_SNAP_TOL = 1e-6'` (1 test(s), first `test_noise_is_snapped_to_zero_and_to_the_reference`)
- **K02 snap tol 1e-8**: `'_SNAP_TOL = 1e-7'` -> `'_SNAP_TOL = 1e-8'` (2 test(s), first `test_noise_is_snapped_to_zero_and_to_the_reference`)
- **K04 clarabel gap_abs 1e-8**: `'"tol_gap_abs": 1e-10'` -> `'"tol_gap_abs": 1e-8'` (2 test(s), first `test_g_four_times_the_covariance_halves_the_book`)
- **K05 clarabel gap_rel 1e-8**: `'"tol_gap_rel": 1e-10'` -> `'"tol_gap_rel": 1e-8'` (2 test(s), first `test_g_four_times_the_covariance_halves_the_book`)
- **K06 clarabel feas 1e-8**: `'"tol_feas": 1e-10'` -> `'"tol_feas": 1e-8'` (1 test(s), first `test_clarabel_receives_its_settings`)
- **K07 clarabel threads default**: `'"max_threads": 1,  # the default (0) is every core: reruns would not be bit-identical'` -> `''` (1 test(s), first `test_clarabel_receives_its_settings`)
- **K08 scs eps_rel 1e-6**: `'"eps_rel": 1e-9'` -> `'"eps_rel": 1e-6'` (1 test(s), first `test_scs_receives_its_settings`)
- **K09 scs max_iters**: `'100_000}'` -> `'10_000}'` (1 test(s), first `test_scs_receives_its_settings`)
- **K10 osqp eps_abs**: `'"eps_abs": 1e-8'` -> `'"eps_abs": 1e-5'` (1 test(s), first `test_osqp_receives_its_settings`)
- **K11 osqp polishing False**: `'"polishing": True'` -> `'"polishing": False'` (1 test(s), first `test_osqp_receives_its_settings`)
- **K13 osqp adaptive rho by time**: `'"adaptive_rho": 1'` -> `'"adaptive_rho": 2'` (1 test(s), first `test_osqp_receives_its_settings`)
- **K15 osqp max solves 20**: `'_OSQP_MAX_SOLVES = 100'` -> `'_OSQP_MAX_SOLVES = 20'` (5 test(s), first `test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5]`)
- **K16 osqp max solves 12**: `'_OSQP_MAX_SOLVES = 100'` -> `'_OSQP_MAX_SOLVES = 12'` (7 test(s), first `test_i_osqp_brackets_lambda_from_either_side[0.002]`)
- **R01 settings not passed**: `'problem.solve(solver=solver, **_SETTINGS[solver])'` -> `'problem.solve(solver=solver)'` (5 test(s), first `test_g_four_times_the_covariance_halves_the_book`)
- **M01 known point tol 1e-6**: `'c.value(1e-9)'` -> `'c.value(1e-6)'` (1 test(s), first `test_h_a_known_point_must_meet_the_solved_problem_margins_included[0.5-infeasible]`)
- **M03 any constraint**: `'return all(bool(c.value'` -> `'return any(bool(c.value'` (4 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **M05 first constraint only**: `'for c in problem.constraints)'` -> `'for c in problem.constraints[:1])'` (1 test(s), first `test_h_a_known_point_must_meet_the_solved_problem_margins_included[0.5-infeasible]`)
- **N01 no finite check**: `'return array if np.isfinite(array).all() else None'` -> `'return array'` (2 test(s), first `test_h_a_solution_that_is_not_finite_is_a_failed_solver[nan]`)
- **N03 NaN only**: `'return array if np.isfinite(array).all() else None'` -> `'return array if not np.isnan(array).any() else None'` (1 test(s), first `test_h_a_solution_that_is_not_finite_is_a_failed_solver[inf]`)
- **C01 no clip**: `'clipped = np.clip(candidate, lower, upper)'` -> `'clipped = candidate.copy()'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **C02 no zero snap**: `'snapped[(np.abs(snapped) <= _SNAP_TOL) & (lower <= 0.0) & (upper >= 0.0)] = 0.0'` -> `'pass'` (1 test(s), first `test_j_the_book_and_the_exact_bounds_come_back_exactly`)
- **C03 no reference snap**: `'snapped[near] = reference[near]'` -> `''` (4 test(s), first `test_e_every_untraded_name_meets_the_dead_band_condition`)
- **C04 zero snap: lower < 0**: `'(lower <= 0.0) & (upper >= 0.0)'` -> `'(lower < 0.0) & (upper >= 0.0)'` (1 test(s), first `test_j_the_book_and_the_exact_bounds_come_back_exactly`)
- **C06 zero snap: no lower test**: `'(lower <= 0.0) & (upper >= 0.0)'` -> `'(upper >= 0.0)'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **C09 ref snap: ref < upper**: `'(reference <= upper)'` -> `'(reference < upper)'` (1 test(s), first `test_j_the_book_and_the_exact_bounds_come_back_exactly`)
- **C10 ref snap: no lower test**: `'(lower <= reference) & (reference <= upper)'` -> `'(reference <= upper)'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **C11 ref snap: no upper test**: `'(lower <= reference) & (reference <= upper)'` -> `'(lower <= reference)'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **C13 clipped book tried first**: `'if not check(snapped):\n        return snapped, ()\n    breaches = check(clipped)\n    return (clipped, ()) if no'` -> `'if not check(clipped):\n        return clipped, ()\n    breaches = check(snapped)\n    return (snapped, ()) if no'` (7 test(s), first `test_d_two_identical_names_split_a_binding_gross_cap_equally`)
- **C14 no clipped fallback**: `'breaches = check(clipped)'` -> `'breaches = check(snapped)'` (1 test(s), first `test_the_clipped_book_is_used_when_only_the_snapped_one_fails`)
- **C15 no post-check at all**: `'if not check(snapped):'` -> `'if True:'` (3 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[fault-post_check_failed]`)
- **C16 post-check of the raw candidate**: `'if not check(snapped):'` -> `'if not check(candidate):'` (1 test(s), first `test_the_clipped_book_is_used_when_only_the_snapped_one_fails`)
- **C17 snap before clip**: `'snapped = clipped.copy()'` -> `'snapped = candidate.copy()'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **C18 dropped weights below 1e-7 even if held**: `'if not check(snapped):'` -> `'snapped[np.abs(snapped) <= _SNAP_TOL] = 0.0\n    if not check(snapped):'` (1 test(s), first `test_the_box_is_clipped_to_and_a_snap_never_leaves_it`)
- **H01 accepts optimal_inaccurate**: `'if status == cp.OPTIMAL:\n            candidate'` -> `'if status in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE):\n            candidate'` (1 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[fault-optimal_inaccurate]`)
- **H02 infeasible always final**: `'elif status == cp.INFEASIBLE and not any(result.feasible_at(p) for p in known_points):'` -> `'elif status == cp.INFEASIBLE:'` (2 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-infeasible]`)
- **H03 infeasible never final**: `'elif status == cp.INFEASIBLE and not any(result.feasible_at(p) for p in known_points):'` -> `'elif False:'` (4 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **H04 not all**: `'not any(result.feasible_at'` -> `'not all(result.feasible_at'` (1 test(s), first `test_h_a_known_point_must_meet_the_solved_problem_margins_included[0.49-solved]`)
- **H08 labels not logged**: `'**labels,'` -> `''` (7 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-solver_error]`)
- **H09 not logged**: `'_log.warning(\n            "optimizer.solver_failed",\n            solver=solver,\n            status=status,\n   '` -> `''` (8 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-solver_error]`)
- **H10 info of the first try**: `'tuple(attempts), result.info)'` -> `'tuple(attempts), 0.0)'` (6 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **H11 all failed -> infeasible**: `'return _ChainResult("solver_failed", None, None, tuple(attempts))'` -> `'return _ChainResult("infeasible", None, None, tuple(attempts))'` (3 test(s), first `test_h_every_solver_failing_is_an_outcome_not_an_exception`)
- **H13 stop after first failure**: `'**labels,\n        )'` -> `'**labels,\n        )\n        break'` (12 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-solver_error]`)
- **H14 reversed order**: `'for solver in solvers:'` -> `'for solver in reversed(solvers):'` (28 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **H15 non-finite logged as optimal**: `'status = "non_finite"'` -> `'pass'` (2 test(s), first `test_h_a_solution_that_is_not_finite_is_a_failed_solver[nan]`)
- **H16 post-check failure logged as optimal**: `'status = "post_check_failed"'` -> `''` (1 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[fault-post_check_failed]`)
- **H17 first solver named**: `'return _ChainResult("solved", book, solver,'` -> `'return _ChainResult("solved", book, solvers[0],'` (10 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-solver_error]`)
- **H18 infeasible attempt not recorded**: `'attempts.append(f"{solver}:{status}")\n            return _ChainResult("infeasible"'` -> `'return _ChainResult("infeasible"'` (4 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **P03 missing = 0**: `'if missing:'` -> `'if False:'`; `'out = values.reindex(list(symbols)).to_numpy'` -> `'out = values.reindex(list(symbols)).fillna(0.0).to_numpy'` (4 test(s), first `test_l_a_bad_input_raises_before_any_solve[mu`)
- **P04 finite check dropped**: `'if not np.isfinite(out).all():'` -> `'if False:'` (3 test(s), first `test_l_a_bad_input_raises_before_any_solve[mu`)
- **P05 inf accepted**: `'if not np.isfinite(out).all():'` -> `'if np.isnan(out).any():'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[mu`)
- **V01 exactly one -> at least one**: `'if (cs.vol_cap is None) == (risk_aversion is None):'` -> `'if cs.vol_cap is None and risk_aversion is None:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[both]`)
- **V03 lambda >= 0**: `'math.isfinite(risk_aversion) and risk_aversion > 0'` -> `'math.isfinite(risk_aversion) and risk_aversion >= 0'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[lambda`)
- **V04 lambda inf**: `'math.isfinite(risk_aversion) and risk_aversion > 0'` -> `'risk_aversion > 0'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[lambda`)
- **V06 borrow negative**: `'math.isfinite(borrow) and borrow >= 0'` -> `'math.isfinite(borrow)'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[borrow`)
- **V09 vol tolerance 0**: `'math.isfinite(vol_tolerance) and 0 < vol_tolerance < 1'` -> `'0 <= vol_tolerance < 1'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[vol`)
- **V10 unknown solver**: `'if unknown or not solvers:'` -> `'if not solvers:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[unknown`)
- **V11 no solver**: `'if unknown or not solvers:'` -> `'if unknown:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[no`)
- **V12 w0 not checked**: `'if not np.isfinite(cs.w0).all():'` -> `'if False:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[w0`)
- **V13 negative cost**: `'if (costs_all < 0).any():'` -> `'if False:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[costs`)
- **V15 validation after the solve (moved)**: `'if (costs_all < 0).any():\n        raise ValueError("costs must not be negative")'` -> `''`; `'if result.book is None:'` -> `'if (costs_all < 0).any():\n        raise ValueError("costs must not be negative")\n    if result.book is None:'` (1 test(s), first `test_l_a_bad_input_raises_before_any_solve[costs`)
- **D01 default solvers without OSQP**: `'solvers: Sequence[str] = _DEFAULTS.solvers'` -> `'solvers: Sequence[str] = ("CLARABEL", "SCS")'` (1 test(s), first `test_h_every_solver_failing_is_an_outcome_not_an_exception`)
- **D03 default vol tolerance 0.05**: `'vol_tolerance: float = _DEFAULTS.vol_tolerance'` -> `'vol_tolerance: float = 0.05'` (5 test(s), first `test_i_osqp_alone_bisects_to_within_the_vol_tolerance[vol]`)
- **D05 default tie break 1e-6**: `'tie_break: float = 0.0,\n    pinned'` -> `'tie_break: float = 1e-6,\n    pinned'` (41 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **Z01 zero box not pinned**: `'restrict(cs, pinned | closed)'` -> `'restrict(cs, pinned)'` (1 test(s), first `test_j_a_name_whose_box_is_zero_is_not_a_variable`)
- **Z02 pinned ignored**: `'restrict(cs, pinned | closed)'` -> `'restrict(cs, closed)'` (3 test(s), first `test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged`)
- **Z05 w0 pinned names get w0**: `'out = np.zeros(len(cs.symbols))'` -> `'out = np.array(cs.w0)'` (2 test(s), first `test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged`)
- **Z07 all pinned: not checked**: `'if check_constraints(full(np.zeros(0)), cs):\n            return failed("infeasible", ())'` -> `''` (1 test(s), first `test_j_every_name_pinned_is_infeasible_when_the_empty_book_fails`)
- **Z09 all pinned: solver_failed**: `'return failed("infeasible", ())'` -> `'return failed("solver_failed", ())'` (1 test(s), first `test_j_every_name_pinned_is_infeasible_when_the_empty_book_fails`)
- **S01 costs of free names only**: `'- costs_all @ np.abs(trade))'` -> `'- (costs_all * keep) @ np.abs(trade))'` (2 test(s), first `test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged`)
- **S02 trade from 0**: `'trade = w - cs.w0'` -> `'trade = w - 0.0'` (9 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[CLARABEL]`)
- **S03 no borrow**: `'value -= borrow * float(np.maximum(-w, 0.0).sum()) + tie'` -> `'value -= tie'` (4 test(s), first `test_f_borrow_charges_shorts_only`)
- **S04 no tie break**: `'+ tie_break * float(trade @ trade)'` -> `''` (7 test(s), first `test_d_two_identical_names_split_a_binding_gross_cap_equally`)
- **S05 penalty not reported**: `'value -= risk_aversion * vol * vol'` -> `'pass'` (3 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **S06 vol of the cap**: `'return MVOSolution("solved", weights, vol,'` -> `'return MVOSolution("solved", weights, cs.vol_cap or vol,'` (48 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **J01 mu sign**: `'out: cp.Expression = mu_free @ w'` -> `'out: cp.Expression = -(mu_free @ w)'` (14 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **J02 costs only if all charged**: `'if costs_free.any():'` -> `'if costs_free.all():'` (1 test(s), first `test_j_the_book_and_the_exact_bounds_come_back_exactly`)
- **J03 costs doubled**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'cp.multiply(2 * costs_free, cp.abs(w - free.w0))'` (2 test(s), first `test_e_an_alpha_below_its_cost_is_not_traded`)
- **J04 costs 5% too high**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'cp.multiply(1.05 * costs_free, cp.abs(w - free.w0))'` (2 test(s), first `test_e_an_alpha_below_its_cost_is_not_traded`)
- **J05 costs from 0**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'cp.multiply(costs_free, cp.abs(w))'` (2 test(s), first `test_e_every_untraded_name_meets_the_dead_band_condition`)
- **J06 costs mean rate**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'costs_free.mean() * cp.abs(w - free.w0)'` (1 test(s), first `test_j_the_book_and_the_exact_bounds_come_back_exactly`)
- **J07 borrow ignored**: `'if borrow > 0:'` -> `'if False:'` (1 test(s), first `test_f_borrow_charges_shorts_only`)
- **J08 borrow on gross**: `'cp.sum(cp.pos(-w))'` -> `'cp.sum(cp.abs(w))'` (1 test(s), first `test_f_borrow_does_not_change_a_long_only_problem`)
- **J09 borrow on longs**: `'cp.sum(cp.pos(-w))'` -> `'cp.sum(cp.pos(w))'` (2 test(s), first `test_f_borrow_does_not_change_a_long_only_problem`)
- **J12 tie break ignored**: `'if tie_break > 0:'` -> `'if False:'` (2 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[CLARABEL]`)
- **J13 tie break from 0**: `'cp.sum_squares(w - free.w0)'` -> `'cp.sum_squares(w)'` (2 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[CLARABEL]`)
- **J14 tie break on norm1**: `'cp.sum_squares(w - free.w0)'` -> `'cp.norm1(w - free.w0)'` (2 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[CLARABEL]`)
- **J15 variance without specific**: `'return cp.sum_squares((form.g @ form.x.T) @ w) + cp.sum_squares(\n            cp.multiply(form.specific_vol, w)'` -> `'return cp.sum_squares((form.g @ form.x.T) @ w)'` (14 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **J16 variance without factors**: `'return cp.sum_squares((form.g @ form.x.T) @ w) + cp.sum_squares(\n            cp.multiply(form.specific_vol, w)'` -> `'return cp.sum_squares(cp.multiply(form.specific_vol, w))'` (5 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **J17 penalty ignored (conic)**: `'goal = goal - risk_aversion * variance(w)'` -> `'pass'` (2 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **J18 penalty 1/2 (conic)**: `'goal = goal - risk_aversion * variance(w)'` -> `'goal = goal - 0.5 * risk_aversion * variance(w)'` (2 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **X01 conic drops the box**: `'families = cvxpy_constraints(w, free)'` -> `"families = {k: v for k, v in cvxpy_constraints(w, free).items() if k != 'box'}"` (5 test(s), first `test_f_borrow_does_not_change_a_long_only_problem`)
- **X05 conic drops gross**: `'families = cvxpy_constraints(w, free)'` -> `"families = {k: v for k, v in cvxpy_constraints(w, free).items() if k != 'gross'}"` (4 test(s), first `test_c_the_penalty_form_at_the_effective_lambda_gives_the_same_book`)
- **X06 conic drops vol**: `'families = cvxpy_constraints(w, free)'` -> `'families = {k: v for k, v in cvxpy_constraints(w, free).items()}'`; `'[c for group in families.values() for c in group])\n        status'` -> `"[c for k, group in families.items() for c in group if k != 'vol'])\n        status"` (25 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **X07 dual sign**: `'max(float(np.squeeze(dual)), 0.0)'` -> `'max(-float(np.squeeze(dual)), 0.0)'` (7 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **X08 dual abs**: `'max(float(np.squeeze(dual)), 0.0)'` -> `'abs(float(np.squeeze(dual)))'` (1 test(s), first `test_h_a_negative_dual_is_noise_and_gives_a_zero_lambda`)
- **X09 lambda = dual/cap**: `'/ (2.0 * cap_used)'` -> `'/ cap_used'` (6 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **X10 cap_used without margin**: `'cap_used = free.vol_cap * (1.0 - _MARGIN)\n                lam'` -> `'cap_used = free.vol_cap\n                lam'` (1 test(s), first `test_b_the_vol_cap_is_a_scalar_cone_and_lambda_is_its_dual_over_twice_the_cap`)
- **X11 dual missing silently 0**: `'if dual is not None:'` -> `'if False:'` (6 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **X12 conic feasible_at False**: `'lambda p: _meets(problem, w, p), lam)'` -> `'lambda p: False, lam)'` (2 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-infeasible]`)
- **X13 conic feasible_at True**: `'lambda p: _meets(problem, w, p), lam)'` -> `'lambda p: True, lam)'` (3 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **Q01 osqp drops gross too**: `'drop=frozenset({"vol"})'` -> `'drop=frozenset({"vol", "gross"})'` (3 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers2]`)
- **Q04 osqp drops the box**: `'[c for group in families.values() for c in group],'` -> `"[c for k, group in families.items() for c in group if k != 'box'],"` (1 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers2]`)
- **Q06 osqp feasible_at True**: `'return _meets(problem, w, point)'` -> `'return True'` (1 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers2]`)
- **Q07 osqp candidate without status**: `'_finite(w.value) if status == cp.OPTIMAL else None'` -> `'_finite(w.value)'` (1 test(s), first `test_i_osqp_failing_in_the_middle_of_the_bisection_is_a_failure`)
- **Q09 osqp floor 0**: `'floor = (1.0 - vol_tolerance) * free.vol_cap'` -> `'floor = 0.0'` (10 test(s), first `test_i_osqp_alone_bisects_to_within_the_vol_tolerance[vol]`)
- **Q10 osqp floor from the default**: `'floor = (1.0 - vol_tolerance) * free.vol_cap'` -> `'floor = (1.0 - _DEFAULTS.vol_tolerance) * free.vol_cap'` (5 test(s), first `test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5]`)
- **Q11 osqp floor of cap_used**: `'floor = (1.0 - vol_tolerance) * free.vol_cap'` -> `'floor = (1.0 - vol_tolerance) * cap_used'` (5 test(s), first `test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5]`)
- **Q12 osqp accepts up to the cap**: `'if floor <= vol <= cap_used:'` -> `'if floor <= vol <= free.vol_cap:'` (4 test(s), first `test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5]`)
- **Q13 osqp accepts over the cap**: `'if floor <= vol <= cap_used:'` -> `'if floor <= vol <= 1.005 * free.vol_cap:'` (8 test(s), first `test_i_osqp_alone_bisects_to_within_the_vol_tolerance[gross`)
- **Q15 osqp count starts at 0**: `'value, solves = 1.0, 1'` -> `'value, solves = 1.0, 0'` (1 test(s), first `test_i_osqp_reaching_its_solve_limit_is_a_failure`)
- **Q17 osqp lambda reported 0**: `'if floor <= vol <= cap_used:\n                return done(status, x, value)'` -> `'if floor <= vol <= cap_used:\n                return done(status, x, 0.0)'` (2 test(s), first `test_i_osqp_alone_bisects_to_within_the_vol_tolerance[vol]`)
- **Q18 osqp no lambda = 0 try**: `'if x is None or form.vol(x) <= cap_used:\n            return done(status, x, 0.0)'` -> `''` (4 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[OSQP]`)
- **Q19 osqp limit returns the last book**: `'return done("bisection_limit", None, value)'` -> `'return done("optimal", x, value)'` (1 test(s), first `test_i_osqp_reaching_its_solve_limit_is_a_failure`)
- **Q20 osqp mid failure continues**: `'if x is None:\n                return done(status, x, value)\n            vol'` -> `'if x is None:\n                value *= 2.0\n                continue\n            vol'` (1 test(s), first `test_i_osqp_failing_in_the_middle_of_the_bisection_is_a_failure`)
- **Q21 osqp penalty form at lambda 1**: `'status, x = at(risk_aversion)'` -> `'status, x = at(1.0)'` (1 test(s), first `test_i_osqp_solves_the_penalty_form_once`)
- **Q22 osqp penalty lambda reported wrong**: `'return done(status, x, risk_aversion)'` -> `'return done(status, x, 0.0)'` (1 test(s), first `test_i_osqp_solves_the_penalty_form_once`)
- **Q23 osqp by the conic form**: `'return penalised() if solver == "OSQP" else conic(solver)'` -> `'return conic(solver)'` (17 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[OSQP]`)
- **Q24 osqp also for SCS**: `'return penalised() if solver == "OSQP" else conic(solver)'` -> `'return conic(solver) if solver == "CLARABEL" else penalised()'` (5 test(s), first `test_h_every_solver_failing_is_an_outcome_not_an_exception`)
- **A01 reference is 0, not w0**: `'_clean(candidate, free.lower, free.upper, free.w0, check)'` -> `'_clean(candidate, free.lower, free.upper, np.zeros(len(free.symbols)), check)'` (3 test(s), first `test_e_every_untraded_name_meets_the_dead_band_condition`)
- **A02 only 0 is a known point**: `'(np.zeros(len(free.symbols)), np.array(free.w0)),'` -> `'(np.zeros(len(free.symbols)),),'` (1 test(s), first `test_h_a_known_point_must_meet_the_solved_problem_margins_included[0.49-solved]`)
- **A04 zero rule also for OSQP**: `'if risk_aversion is None and result.solver != "OSQP":'` -> `'if risk_aversion is None:'` (2 test(s), first `test_i_osqp_alone_bisects_to_within_the_vol_tolerance[vol]`)
- **A05 no zero rule**: `'lam = 0.0\n    return solution'` -> `'pass\n    return solution'` (2 test(s), first `test_d_no_alpha_and_no_book_stays_exactly_in_cash`)
- **A09 zero rule inverted**: `'if cs.form.vol(full(result.book).to_numpy()) < cs.vol_cap'` -> `'if cs.form.vol(full(result.book).to_numpy()) > cs.vol_cap'` (8 test(s), first `test_b_the_cap_form_and_its_effective_risk_aversion`)
- **A10 failed outcome always solver_failed**: `'return failed(result.outcome, result.attempts)'` -> `'return failed("solver_failed", result.attempts)'` (4 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **T01 offset not added**: `'turnover_offset=cs.turnover_offset + math.fsum(np.abs(cs.w0[out]))'` -> `'turnover_offset=cs.turnover_offset'` (8 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T02 offset replaces**: `'turnover_offset=cs.turnover_offset + math.fsum(np.abs(cs.w0[out]))'` -> `'turnover_offset=math.fsum(np.abs(cs.w0[out]))'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T03 offset signed**: `'math.fsum(np.abs(cs.w0[out]))'` -> `'math.fsum(cs.w0[out])'` (3 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T04 offset of the kept**: `'math.fsum(np.abs(cs.w0[out]))'` -> `'math.fsum(np.abs(cs.w0[keep]))'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T05 unknown accepted**: `'if unknown:\n        raise ValueError(f"pinned names'` -> `'if False:\n        raise ValueError(f"pinned names'` (1 test(s), first `test_restrict_refuses_a_name_outside_the_set`)
- **T06 lower >= 0 barred**: `'(cs.lower > 0.0)'` -> `'(cs.lower >= 0.0)'` (6 test(s), first `test_j_a_name_whose_box_is_zero_is_not_a_variable`)
- **T07 upper <= 0 barred**: `'(cs.upper < 0.0)'` -> `'(cs.upper <= 0.0)'` (5 test(s), first `test_j_a_name_whose_box_is_zero_is_not_a_variable`)
- **T08 lower bar dropped**: `'((cs.lower > 0.0) | (cs.upper < 0.0))'` -> `'(cs.upper < 0.0)'` (1 test(s), first `test_restrict_refuses_a_name_whose_exact_box_excludes_zero[0.01-0.05]`)
- **T09 upper bar dropped**: `'((cs.lower > 0.0) | (cs.upper < 0.0))'` -> `'(cs.lower > 0.0)'` (1 test(s), first `test_restrict_refuses_a_name_whose_exact_box_excludes_zero[-0.05--0.01]`)
- **T10 bar on names not pinned**: `'barred = out & ('` -> `'barred = ('` (5 test(s), first `test_h_a_true_infeasibility_is_returned_as_such[solvers0]`)
- **T11 writeable arrays**: `'return _read_only(array[keep])'` -> `'return array[keep]'` (8 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T12 lower from box_lower**: `'lower=cut(cs.lower),\n        upper'` -> `'lower=cut(cs.box_lower),\n        upper'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T13 upper from box_upper**: `'upper=cut(cs.upper),'` -> `'upper=cut(cs.box_upper),'` (5 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T15 single_long dropped**: `'single_long=cut_if_set(cs.single_long)'` -> `'single_long=None'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T16 adv_cap dropped**: `'adv_cap=cut_if_set(cs.adv_cap)'` -> `'adv_cap=None'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T17 betas dropped**: `'betas=cut_if_set(cs.betas)'` -> `'betas=None'` (4 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T18 sectors of the pinned**: `'sectors=tuple(s for s, k in zip(cs.sectors, keep, strict=True) if k)'` -> `'sectors=cs.sectors[: int(keep.sum())]'` (6 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T19 style_x not cut**: `'style_x=cut(cs.style_x),'` -> `''` (6 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T20 not_shortable all false**: `'not_shortable=cut(cs.not_shortable)'` -> `'not_shortable=_read_only(np.zeros(int(keep.sum()), dtype=bool))'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T21 adv_unusable all false**: `'adv_unusable=cut(cs.adv_unusable)'` -> `'adv_unusable=_read_only(np.zeros(int(keep.sum()), dtype=bool))'` (5 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T22 specific vol of others**: `'specific_vol=cut(cs.form.specific_vol))'` -> `'specific_vol=_read_only(cs.form.specific_vol[: int(keep.sum())].copy()))'` (7 test(s), first `test_j_a_name_whose_box_is_zero_is_not_a_variable`)
- **T23 x of others**: `'x=cut(cs.form.x)'` -> `'x=_read_only(cs.form.x[: int(keep.sum())].copy())'` (8 test(s), first `test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged`)
- **T24 box_lower not cut from box**: `'box_lower=cut(cs.box_lower)'` -> `'box_lower=cut(cs.lower)'` (7 test(s), first `test_restrict_equals_the_set_built_on_the_remaining_names[pinned0-fund]`)
- **T25 w0 zeroed**: `'w0=cut(cs.w0),'` -> `'w0=_read_only(np.zeros(int(keep.sum()))),'` (15 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[CLARABEL]`)
- **G04 book put back on the wrong names**: `'out[keep] = book'` -> `'out[: len(book)] = book'` (2 test(s), first `test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged`)
- **G07 osqp lambda=0 failure ignored**: `'if x is None or form.vol(x) <= cap_used:'` -> `'if x is not None and form.vol(x) <= cap_used:'` (2 test(s), first `test_h_every_solver_failing_is_an_outcome_not_an_exception`)
- **G09 raw candidate returned, not the cleaned book**: `'_ChainResult("solved", book, solver'` -> `'_ChainResult("solved", candidate, solver'` (6 test(s), first `test_d_two_identical_names_split_a_binding_gross_cap_equally`)
- **G10 osqp penalty 3% low**: `'cp.Maximize(objective(w) - lam * variance(w))'` -> `'cp.Maximize(objective(w) - 0.97 * lam * variance(w))'` (1 test(s), first `test_i_osqp_solves_the_penalty_form_once`)
- **G11 g transposed in the penalty**: `'cp.sum_squares((form.g @ form.x.T) @ w)'` -> `'cp.sum_squares((form.g.T @ form.x.T) @ w)'` (5 test(s), first `test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda`)
- **G12 penalty form of cost: signed trade**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'cp.multiply(costs_free, cp.pos(w - free.w0))'` (2 test(s), first `test_d_no_alpha_and_no_book_stays_exactly_in_cash`)
- **G14 osqp: costs ignored**: `'cp.Maximize(objective(w) - lam * variance(w))'` -> `'cp.Maximize(mu_free @ w - lam * variance(w))'` (1 test(s), first `test_d_the_tie_break_weighs_the_squared_trade_from_the_book[OSQP]`)
- **G16 solver name logged only for the last**: `'solver=solver,\n            status=status,'` -> `'solver=solvers[-1],\n            status=status,'` (8 test(s), first `test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-solver_error]`)
- **G21 clarabel with a time limit**: `'"max_threads": 1,'` -> `'"time_limit": 10.0,\n    "max_threads": 1,'` (1 test(s), first `test_clarabel_receives_its_settings`)
- **G23 scs with a time limit**: `'"max_iters": 100_000}'` -> `'"max_iters": 100_000, "time_limit_secs": 10.0}'` (1 test(s), first `test_scs_receives_its_settings`)
- **G25 vol cap of the set scaled 1% down in osqp**: `'cap_used = free.vol_cap * (1.0 - _MARGIN)\n        floor'` -> `'cap_used = 0.997 * free.vol_cap * (1.0 - _MARGIN)\n        floor'` (5 test(s), first `test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5]`)
- **G27 held names not charged on exit**: `'cp.multiply(costs_free, cp.abs(w - free.w0))'` -> `'cp.multiply(costs_free, cp.abs(w - free.w0) - cp.pos(cp.multiply(np.sign(free.w0), free.w0 - w)))'` (9 test(s), first `test_d_no_alpha_and_no_book_stays_exactly_in_cash`)
## Surviving automatic mutants

- L123 const 1e-09 -> 1.5000000000000002e-09
- L127 if False: 'values is None'
- L145 >= -> >: 'upper >= 0.0' - needs a test (test_x05_shrink_only_shorts_come_back_exactly)
- L146 <= -> <: 'np.abs(snapped - reference) <= _SNAP_TOL'
- L146 <= -> <: 'lower <= reference' - needs a test (test_x05_shrink_only_shorts_come_back_exactly)
- L145 <= -> <: 'np.abs(snapped) <= _SNAP_TOL'
- L218 if False: 'values.index.has_duplicates'
- L222 const 10 -> 11
- L239 <= -> <: 'cs.vol_cap <= _ZERO_TOL'
- L247 < -> <=: '0 < vol_tolerance < 1' - needs a test (test_x19_more_bad_inputs[kw2])
- L247 const 1 -> 2 - needs a test (test_x19_more_bad_inputs[kw2])
- L241 const 0 -> 1
- L319 ifexp->else: 'risk_aversion if risk_aversion is not None else 0.0' - needs a test (test_x20_all_pinned_penalty_form_reports_its_lambda)
- L328 > -> >=: 'borrow > 0'
- L330 > -> >=: 'tie_break > 0'
- L432 < -> <=: 'cs.form.vol(full(result.book).to_numpy()) < cs.vol_cap * (1.'
- L348 const 0.0 -> 1.0
- L385 <= -> <: 'form.vol(x) <= cap_used'
- L389 const 1.0 -> 1.5
- L396 <= -> <: 'floor <= vol <= cap_used'
- L396 <= -> <: 'floor <= vol <= cap_used'
- L398 > -> >=: 'vol > cap_used'
- L320 const 0 -> 1
- L432 * -> /: 'cs.vol_cap * (1.0 - _MARGIN)'
- L317 const 0 -> 1
- L404 const 2.0 -> 3.0
- L432 - -> +: '1.0 - _MARGIN'
- L289 const True -> False
- L406 const 2.0 -> 3.0