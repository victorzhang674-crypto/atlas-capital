# Task 6 review, key "chain" (commit 0d7a4f3)

Copies: `copy` = base unchanged; `copy7` = base + a sketch of Task 7's cvxpy forms (needed to reach fund-level sets);
`copy8` = base + the OSQP change of C1; `copy9` = both. Scripts in `scripts/`, raw output in `out_*.txt`.
No [context-guard] message was seen.

## 1. Spec check (optimizer.py unless stated)
| Item | Verdict | Where |
|---|---|---|
| R4.2 exact boxes without margin | met | constraints.py:373-380 |
| R4.3 pins removed, exact 0.0, closing trades in turnover, check on the full set | met | 288-298, 414; constraints.py:255-296 |
| R4.4 clip, snap, post-check, clipped as second try | met | 143-151 |
| R5 chain, one seam, settings, accept only optimal + post-check, non-optimal logged and counted | met | 85-93, 169-195 |
| R5 log carries level, pod, solver, status | solver and status met; level and pod planned for Task 8 | 188-194 |
| R5 OSQP QP form | written as specified, but does not work from about 60 names: C1 | 356-409 |
| D2 restrict refuses unknown names and boxes without 0; equals the rebuilt set | met | constraints.py:262-269 |
| D3 MVOSolution fields, objective from one numpy function over all names | met; a bad dual goes through: C2 | 199-213, 300-311 |
| D4 no division by zero; every name pinned needs no solve | met | 239-242, 316-320 |
| D5 chain knows nothing about MVO; `_run_solver` the only `problem.solve` | met | 154-195, 90 |
| D6 known points, margins included; first true infeasible is the answer; other statuses are failures | met | 120-123, 184-186 |
| D7 clean-up order | met | 143-151 |
| D8 lambda = 0 first, double, bisect on log, solve limit | met to the letter; see C1 | 384-409 |
| D9 no clock, one thread | met | 52-69 |
| D10 settings honoured | met, tests spy on what the solvers receive | tests |

## 2. Infeasibility
- `out_width.txt`: turnover room delta above the least needed. Clarabel says infeasible for delta < 2e-6 and solves from 2.05e-6 (12, 100, 500 names). So the true set is not empty but the chain says "infeasible" for 0 <= delta < 2 margins.
- `out_margin.txt`: w0 passes the true limits, turnover room 0 to 1.5e-6: "infeasible"; 2.5e-6: solved.
- Consequence: Task 10 would record a relaxation of at most a few 1e-6 (or KEPT_BOOK if `relaxation_order` is empty). Needs a coincidence of 2e-6 of NAV. Intended by D6 and R10 ("barely infeasible"); it fails safe. Not a finding.
- Level 1 cannot be infeasible: 0 meets every pod-level set, margins included.
- lower == upper == single cap, or lower within one margin of a cap: "infeasible" (`out_bands.txt`). Not reachable now: every box built by the module contains 0. Stage 44 should know it if it passes a `box` that excludes 0.
- Bands of width 1e-12 to 2.1e-6, on net and on net + beta, 12 and 150 names: Clarabel solves all.
- `out_fuzz.txt`: 700 random fund-level sets: 362 solved, 0 oracle breaches; 338 infeasible, 335 confirmed by an independent HiGHS LP, 3 by the least vol being above the cap (`scripts/fuzz2.py`).
- `out_fuzz3.txt`: SCS alone and OSQP alone never said infeasible where Clarabel solved (124 sets).
- Books solved under tight limits still count as known points when reused as w0 (60 of 60).

## 3. Robustness
- `out_exc.txt`: 40 extreme inputs x 4 solver lists. The only exception out of the chain is cvxpy's ValueError at risk_aversion 1e308.
- `out_inject.txt`: injected faults; see C2, C3, C4, C8.
- n = 1, boxes {0}, near-zero boxes, lower == upper, -W error on the normal paths: fine.

## 4. restrict
`out_restr.txt`: 400 random sets (fund and pod; netting box, shrink-only, unusable ADV, unshortable, offset): equal field by field. 1600 books: same breaches on the full and the restricted set; every cvxpy family agrees with the numpy measure at the tightened limit.

## 5. Reuse (`scripts/reuse.py`, optimizer.py unchanged)
- Tracking error: fits as it is. Clarabel against the closed form (vol only): worst 1.3e-6 over 148 cases, 2 above 1e-6 (Task 8's test asks for 1e-6: choose its data with that in mind).
- Phase 1: fits with candidate = [w, slacks] and slacks recomputed from the cleaned book in `accept`. Task 10 (a) end to end on 20 seeds: relaxed_to 0.500003, main solve accepted for all three solvers.
- Does not fit: `_meets` takes one variable (phase 1 needs its slacks set first; a mapping variable -> value would do); `solve_mvo` takes no labels; an empty solver list.
- Nothing MVO-specific in `_solve_chain`, `_clean`, `_run_solver`.
- Tracking error divided by sigma(s)^2 fails on Clarabel and SCS for gross(s) <= 1e-4; only reachable with min_position = 0.

## 6. Logging
The JSON line carries run_id and mode inside a run (`add_run_context`), checked in `log.jsonl`. `structlog.contextvars.bound_contextvars(pod=..., problem_level=...)` around the call also reaches it, and a test sees it with `capture_logs(processors=[merge_contextvars])`.

## Findings
C1 major, C2-C6 minor, C7-C8 nit: texts in the structured result.
- C1 numbers: `out_osqp.txt`, `out_osqp_fix.txt`, and `scripts/osqp2.py` (base: 3/5, 0/5, 0/5 at 45, 60, 120 names; copy8: 5/5 each; the 85 tests pass in both).
