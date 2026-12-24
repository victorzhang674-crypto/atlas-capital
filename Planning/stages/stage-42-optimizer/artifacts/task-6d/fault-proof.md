# Task 6d fault proof (2026-12-24, code and tests after the part 9 slack-test amendment)

Each fault was injected into a copy of `src/`, `tests/`, `config/`, `pyproject.toml` under `$TMPDIR`
(script: `fault-proof.py.txt`; `test_optimizer.py`, `test_constraints.py`, `test_optimizer_config.py`,
`pytest -x`). The unmodified copy was green. Faults: the review's surviving ones (`G24`, its no-op, left
out), faults for items 1-6 (`I...`) and the widened clip box (`CLIP`).

**88 faults: 74 killed, 14 survive.** Why each survivor is accepted:

| Fault | Reason it survives |
|---|---|
| K03 | `_TIE_BREAK`'s value: Task 8 pins it (plan, Task 8). Only the removed platform-dependent slack test killed it |
| Q03 | OSQP dropping the ADV family fails safe (the post-check refuses the book); Task 7's T10 (ADV binding, OSQP alone) covers it |
| Q14 | equivalent: only the start of the bracket, so the number of solves |
| Q25 | equivalent: a 1e-6 penalty at `lambda = 0` |
| K12 | equivalent: cvxpy sets `polishing` on every new OSQP setup |
| K14 | equivalent: 50 is OSQP 1.1.3's own default interval |
| K17 | the value 100 is a free choice; the bound itself is tested with a patched 3 |
| P02 | equivalent: `reindex` raises on a duplicated index |
| D02 | equivalent today: the hard-coded tuple equals the config default |
| Z03 | not reachable: no builder makes a box `{x}` with x != 0, and `restrict` would raise |
| Z06 | equivalent: pinned names are 0 and their boxes contain 0 |
| Q08 | equivalent within the 1e-6 margin: only the slice between `cap_used` and the cap differs, and the post-check is at the true cap |
| Q16 | equivalent: only the number of bisection solves changes |
| G17 | no effect at pod level (no turnover cap); Task 7's pinned-held-name test must kill it |

## Item 1's faults against the amended slack tests only (i) and (ii)

(i) `test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book`, (ii)
`test_i_osqp_returns_no_book_when_it_stops_converging_before_the_certificate`: six of seven item-1
variants are killed. I1b (the stop also after a solved probe) survives them by construction, both
forcing a failed probe; `test_i_the_slack_stop_is_only_for_a_failed_probe` (small, converges on any
platform) kills it.

faults: 7; SURVIVES: 1, killed: 6

| Fault | What | Result | First test that failed |
|---|---|---|---|
| I1a | no probe bound | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1b | slack stop always (also after a solved probe) | SURVIVES |  |
| I1c | slack stop takes any book below the floor | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1d | slack stop never | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1e | certificate without the squares | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1f | certificate with a sum | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1g | slack book reports its lambda | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |

## All faults

| Fault | What | Result | First test that failed |
|---|---|---|---|
| K03 | tie break const 1e-3 | SURVIVES |  |
| K12 | osqp polishing key removed | SURVIVES |  |
| K14 | osqp interval removed | SURVIVES |  |
| K17 | osqp max solves 100000 | SURVIVES |  |
| R02 | swallows every exception | killed | test_h_a_programming_error_is_not_a_solver_error[DCPError] |
| R03 | inaccurate reported as optimal | killed | test_h_the_solvers_status_is_passed_on |
| R04 | warm_start False | killed | test_osqp_receives_its_settings |
| M02 | known point tol 1e-7 | killed | test_h_a_known_point_may_miss_a_constraint_by_round_off_only |
| M04 | last constraint not looked at | killed | test_h_a_book_over_the_vol_cap_is_not_a_known_point |
| N02 | any finite | killed | test_h_one_nan_in_the_solution_is_enough |
| C05 | zero snap: upper > 0 | killed | test_j_shrink_only_shorts_come_back_exactly |
| C07 | zero snap: no upper test | killed | test_the_clean_up_of_shorts_and_of_a_reference_outside_the_box |
| C08 | ref snap: lower < ref | killed | test_j_shrink_only_shorts_come_back_exactly |
| C12 | reference before zero | killed | test_the_clean_up_of_shorts_and_of_a_reference_outside_the_box |
| H05 | infeasible_inaccurate final | killed | test_h_only_infeasible_is_an_answer[infeasible_inaccurate] |
| H06 | unbounded final as infeasible | killed | test_h_only_infeasible_is_an_answer[unbounded] |
| H07 | breaches not logged | killed | test_h_the_log_has_no_error_text_when_nothing_was_raised_and_details_each_breach |
| H12 | failed after one infeasible -> infeasible | killed | test_h_a_false_infeasible_then_failures_is_solver_failed |
| P01 | positional, not by symbol | killed | test_j_mu_and_costs_are_read_by_symbol |
| P02 | duplicates accepted | SURVIVES |  |
| P06 | extra names refused | killed | test_j_a_name_in_mu_that_is_not_in_the_set_is_ignored |
| V02 | cap <= 0 only | killed | test_l_more_bad_inputs[a |
| V05 | borrow inf | killed | test_l_more_bad_inputs[infinite |
| V07 | tie break inf | killed | test_l_more_bad_inputs[infinite |
| V08 | vol tolerance >= 1 | killed | test_l_more_bad_inputs[vol |
| V14 | all costs negative | killed | test_l_more_bad_inputs[one |
| D02 | default solvers hard-coded same | SURVIVES |  |
| D04 | default vol tolerance 0.001 | killed | test_the_defaults_of_solve_mvo_are_the_configs |
| Z03 | any fixed box pinned | SURVIVES |  |
| Z04 | pinned silently cut to known names | killed | test_l_more_bad_inputs[an |
| Z06 | post-check on the free set only | SURVIVES |  |
| Z08 | all pinned: lambda 0 | killed | test_j_every_name_pinned_reports_its_lambda_in_the_penalty_form |
| J10 | borrow doubled | killed | test_a_costs_and_borrow_on_a_diagonal_model[CLARABEL] |
| J11 | borrow 20% low | killed | test_a_costs_and_borrow_on_a_diagonal_model[CLARABEL] |
| X02 | conic drops single_long | killed | test_i_osqp_solves_a_large_pod_with_the_vol_cap_binding[60] |
| X03 | conic drops single_short | killed | test_i_osqp_solves_a_large_pod_with_the_vol_cap_binding[60] |
| X04 | conic drops adv | killed | test_j_a_name_at_its_adv_cap_is_held_there_by_the_conic_solve |
| Q02 | osqp drops single names too | killed | test_i_osqp_solves_a_large_pod_with_the_vol_cap_binding[60] |
| Q03 | osqp drops adv too | SURVIVES |  |
| Q05 | osqp feasible_at False | killed | test_h_a_false_infeasible_then_failures_is_solver_failed |
| Q08 | osqp slack test at the true cap | SURVIVES |  |
| Q14 | osqp starts at 1e3 | SURVIVES |  |
| Q16 | osqp arithmetic mean | SURVIVES |  |
| Q25 | osqp lambda 0 book ignores tie break | SURVIVES |  |
| A03 | only w0 is a known point | killed | test_h_zero_is_a_known_point_when_the_book_breaches |
| A06 | zero rule within 1e-3 | killed | test_h_lambda_is_zero_only_beyond_the_binding_tolerance[2e-05-True] |
| A07 | zero rule within 1e-1 | killed | test_h_lambda_is_zero_only_beyond_the_binding_tolerance[2e-05-True] |
| A08 | zero rule at 1e-9 | killed | test_h_lambda_is_zero_only_beyond_the_binding_tolerance[5e-06-False] |
| T14 | single_short from single_long | killed | test_j_restrict_keeps_the_long_and_short_caps_apart |
| G01 | mu and costs of the wrong names when some are pinned | killed | test_j_a_pinned_solve_is_the_solve_of_the_remaining_names[CLARABEL] |
| G02 | mu only | killed | test_j_a_pinned_solve_is_the_solve_of_the_remaining_names[CLARABEL] |
| G03 | costs only | killed | test_j_a_pinned_solve_is_the_solve_of_the_remaining_names[CLARABEL] |
| G05 | borrow on new shorts only | killed | test_a_costs_and_borrow_on_a_diagonal_model[CLARABEL] |
| G06 | borrow on the short trade beyond a held short | killed | test_a_costs_and_borrow_on_a_diagonal_model[CLARABEL] |
| G08 | MVOSolution not frozen | killed | test_j_a_solution_is_frozen |
| G13 | cost of buying only half on sells | killed | test_a_costs_and_borrow_on_a_diagonal_model[CLARABEL] |
| G15 | osqp: tie break only | killed | test_a_costs_and_borrow_on_a_diagonal_model[OSQP] |
| G17 | fund-level pinned names keep turnover offset out | SURVIVES |  |
| G18 | conic: post-check tolerance: accept loosened | killed | test_h_a_book_a_hair_over_the_vol_cap_is_refused_and_named |
| G19 | post-check ignores vol | killed | test_h_the_log_has_no_error_text_when_nothing_was_raised_and_details_each_breach |
| G20 | post-check ignores all but gross and vol | killed | test_h_a_single_name_breach_is_refused |
| G22 | osqp with a time limit | killed | test_osqp_has_no_time_limit |
| G26 | weights index without name | killed | test_j_the_weights_are_indexed_by_symbol |
| I2a | no_dual: a missing dual accepted | killed | test_h_a_vol_dual_that_is_missing_or_not_finite_is_a_failed_solver[None] |
| I2b | no_dual: a non-finite dual accepted | killed | test_h_a_vol_dual_that_is_missing_or_not_finite_is_a_failed_solver[nan] |
| I2c | dual judged whatever the status | killed | test_h_a_missing_dual_does_not_hide_the_status_of_a_solve_that_did_not_end |
| I3a | SolverError not caught | killed | test_h_a_solver_error_raised_by_cvxpy_is_the_solver_error_status |
| I3b | ValueError not caught | killed | test_h_a_library_error_is_the_solver_error_status[ValueError] |
| I3c | ArithmeticError not caught | killed | test_h_a_library_error_is_the_solver_error_status[ArithmeticError] |
| I3d | OSQPException not caught | killed | test_h_a_library_error_is_the_solver_error_status[OSQPException] |
| I3e | every Exception caught | killed | test_h_a_programming_error_is_not_a_solver_error[DCPError] |
| I4a | exception text not collected | killed | test_h_the_log_carries_the_text_of_the_solvers_exception[CLARABEL] |
| I4b | error not logged | killed | test_h_the_log_carries_the_text_of_the_solvers_exception[CLARABEL] |
| I4c | breach detail empty | killed | test_h_the_log_has_no_error_text_when_nothing_was_raised_and_details_each_breach |
| I4d | value and threshold swapped | killed | test_h_the_log_has_no_error_text_when_nothing_was_raised_and_details_each_breach |
| I4e | conic error dropped | killed | test_h_the_log_carries_the_text_of_the_solvers_exception[CLARABEL] |
| I4f | OSQP error dropped | killed | test_h_the_log_carries_the_text_of_the_solvers_exception[OSQP] |
| I5 | empty solver list allowed | killed | test_h_a_chain_without_solvers_raises |
| I6a | snapped book keeps -0.0 | killed | test_no_weight_comes_out_as_minus_zero |
| I6b | clipped book keeps -0.0 | killed | test_no_weight_comes_out_as_minus_zero |
| I1a | no probe bound | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1b | slack stop always (also after a solved probe) | killed | test_i_osqp_brackets_lambda_from_either_side[0.002] |
| I1c | slack stop takes any book below the floor | killed | test_i_osqp_solves_a_large_pod_with_the_vol_cap_binding[60] |
| I1d | slack stop never | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1e | certificate without the squares | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1f | certificate with a sum | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| I1g | slack book reports its lambda | killed | test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book |
| CLIP | clip box widened by 1 in solve_mvo | killed | test_h_a_solve_is_clipped_to_the_exact_box |
