# Task 10 fault proof (37 faults, throwaway copies under $TMPDIR)

Runner: `fault-proof.py.txt` with `faults.json`, over `test_optimizer.py` and `test_constraints.py`.
The first run had 6 survivors (F08, F30, F31, F32, F33, F37); four tests were added for F08, F31,
F33 and F37. The run below is the final one.

Survivors, both equivalent:
- **F30** (the OSQP "only vol is breached" shortcut judged at the true limits): the shortcut saves
  one QP. When `s` breaches nothing but `vol` at the relaxed limits, the QP with `vol` dropped
  returns `s` itself, which is then scaled exactly as the shortcut scales it.
- **F32** (no `slack >= 0` in phase 1): a negative slack can only arise for a limit that needs no
  relaxing, and every slack at or below `_ZERO_TOL` is handled the same way.

```
control (unmodified copy): 706 passed, 7 warnings in 15.03s
faults: 37; SURVIVES: 2, killed: 35

| Fault | What | Result | First test that failed |
|---|---|---|---|
| F01 | phase 1 takes the order as given (most given-up first) | killed | test_t10d_the_order_decides_what_is_given_up[turnover_first] |
| F02 | a family is not dropped while its own slack is minimised | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F03 | earlier families are not held at their relaxed limits | killed | test_t10bc_a_style_the_net_floor_forces[b_style_only] |
| F04 | relaxed_to without the margins | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F05 | a slack of solver noise is recorded | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F06 | a small slack is not recorded | killed | test_t10f_a_barely_infeasible_turnover_cap_is_recorded |
| F07 | no minimisation of the sum of slacks | killed | test_t10bc_a_style_the_net_floor_forces[b_style_only] |
| F08 | the largest slack is not held in the second stage | killed | test_t10e_the_largest_slack_comes_before_the_sum |
| F09 | the first stage minimises the sum, not the largest | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| F10 | phase 1 is not post-checked | killed | test_t10i_a_phase_1_answer_is_post_checked[hard_breach] |
| F11 | OSQP is offered a phase-1 problem | killed | test_t10i_a_solver_failure_anywhere_keeps_the_book[phase1] |
| F12 | relaxation also after a solver failure | killed | test_a_fund_whose_solvers_all_fail_keeps_its_book |
| F13 | no retry | killed | test_t10i_a_main_solve_that_is_still_infeasible_gets_the_zero_slacks_and_one_retry |
| F14 | the retry records nothing new | killed | test_t10i_a_main_solve_that_is_still_infeasible_gets_the_zero_slacks_and_one_retry |
| F15 | phase-1 attempts are not reported | killed | test_t10i_the_attempts_name_the_phase_1_problem |
| F16 | no word of the missing conic solver | killed | test_t10_without_a_conic_solver_nothing_is_relaxed_and_the_alert_says_so |
| F17 | the conic text is always added | killed | test_the_kept_book_alert_names_the_refused_closings_by_pod_and_reason |
| F18 | an empty book over the turnover cap is OPTIMAL | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
| F19 | the empty book is relaxed although turnover is not in the order | killed | test_t10k_a_close_out_above_an_unrelaxable_cap_keeps_the_book[weights-nothing] |
| F20 | the empty book is relaxed although a hard band is breached | killed | test_t10k_a_hard_band_without_zero_keeps_the_book[weights-floor] |
| F21 | the empty book records the cap, not what it trades | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
| F22 | a relaxed book is reported OPTIMAL | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F23 | the report drops the relaxations | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F24 | a relaxed limit is also listed as binding | killed | test_t10f_a_barely_infeasible_turnover_cap_is_recorded |
| F25 | empty books skip level 2 again | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
| F26 | an empty set needs a benchmark | killed | test_p13_a_missing_benchmark_is_not_an_error_with_nothing_held |
| F27 | _meets accepts a missing variable | killed | test_t10l_a_missing_variable_raises |
| F28 | _meets sets no value | killed | test_h_a_failed_solver_is_logged_and_the_next_one_is_tried[<lambda>-infeasible] |
| F29 | the netting post-check ignores relaxed limits | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F30 | the OSQP shortcut ignores relaxed limits | SURVIVES |  |
| F31 | phase 1 has no known points | killed | test_t10i_a_false_infeasible_in_phase_1_goes_on_to_the_next_solver |
| F32 | slacks may be negative | SURVIVES |  |
| F33 | phase 1 logs as the netting problem | killed | test_t10i_a_false_infeasible_in_phase_1_goes_on_to_the_next_solver |
| F34 | phase-1 failure text swapped | killed | test_the_kept_book_alert_names_the_refused_closings_by_pod_and_reason |
| F35 | main failure text swapped | killed | test_t10i_a_solver_failure_anywhere_keeps_the_book[main] |
| F36 | the main solve keeps the true limits | killed | test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap[0] |
| F37 | phase 1 drops the vol cap | killed | test_t10_the_vol_cap_holds_in_phase_1 |
```
