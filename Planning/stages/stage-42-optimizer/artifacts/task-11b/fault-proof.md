# Task 11b fault proof (45 faults, throwaway copies under $TMPDIR)

`P..` are the verifier's numbers (the faults it found still alive with the Task 12 tests, plus P25 and
P26; P07 and P09 injected the retry, which is gone). `Q..` are faults in Task 11b's own code.
Over `test_optimizer.py` and `test_constraints.py`, without the timing tests, Hypothesis shrinking off.

- First run: 41 killed, P25 a hang, P23, P43 and Q12 alive. Tests were added for P23 and Q12, and the
  several-passes test was given a third pass so that it fails for P25 by itself.
- **P43 is equivalent** since B-7: a small name the fund keeps has a loss measured from its own weight
  at pinning, which is zero, and `dust` leaves out every name in the book.
- **F30** of Task 10 (the OSQP shortcut judged at the true limits) is still equivalent: when `s` breaks
  nothing but `vol` at the relaxed limits, the QP with `vol` dropped returns `s`, scaled the same way.
  **F36** is killed (`f30-f36.txt`).

The run below is the final one.

```
control (unmodified copy): 784 passed, 11 warnings in 29.30s
faults: 45; HANG (400 s): 1, SURVIVES: 1, killed: 43

| Fault | What | Result | First test that failed |
|---|---|---|---|
| P03 | every style relaxed by the largest slack | killed | test_t10bc_a_style_the_net_floor_forces[b_style_only] |
| P10 | slack threshold 1e-6 | killed | test_b3_a_style_cap_a_hair_above_the_floor_is_not_a_kept_book[1.5] |
| P13 | style dropped in phase 1 though not in the order | killed | test_p6_phase_1_honours_every_hard_family[turnover_only_order] |
| P14 | a relaxed book lists no binding limit | killed | test_p8_a_relaxed_report_still_says_what_binds_and_who_solved |
| P16 | known points with negative slacks | killed | test_p1_a_false_infeasible_in_the_second_stage_does_not_raise[style_first] |
| P17 | w0 is not a known point | killed | test_p1_a_false_infeasible_in_the_second_stage_does_not_raise[style_first] |
| P22 | an emptied re-solve is accepted unchecked | killed | test_p3_pins_that_empty_the_book_under_a_net_floor_keep_the_last_book |
| P23 | an emptied re-solve is judged at the true limits | killed | test_p3_an_emptied_re_solve_of_held_names_passes_at_the_relaxed_turnover |
| P24 | an infeasible dust re-solve gives KEPT_BOOK | killed | test_p3_pins_that_empty_the_book_under_a_net_floor_keep_the_last_book |
| P25 | a second level-2 pass forgets the pins | HANG (400 s) |  |
| P26 | one level-2 pass only | killed | test_property_every_constraint_is_honoured |
| P27 | a held name trimmed below the minimum stays | killed | test_p3_a_seeded_world_with_several_dust_passes_ends_clean |
| P28 | no dust pass for held pods | killed | test_p9_a_held_pod_scaled_below_the_minimum_is_solved_again |
| P29 | a failed level-1 re-solve counted as lost | killed | test_p9_a_failed_level_1_re_solve_counts_the_dust_once |
| P31 | the dust alert is not logged | killed | test_p9_the_dust_alert_is_logged |
| P35 | not_shortable missing for a dust short | killed | test_p9_a_dust_short_that_cannot_be_shorted_is_closed_as_not_shortable |
| P36 | phase 1 drops the beta band | killed | test_property_every_constraint_is_honoured |
| P37 | phase 1 drops the sector caps | killed | test_t10j_no_infeasible_problem_raises_and_hard_limits_hold |
| P38 | phase 1 drops the ADV caps | killed | test_property_every_constraint_is_honoured |
| P39 | phase 1 drops the single-name caps | killed | test_t10j_no_infeasible_problem_raises_and_hard_limits_hold |
| P41 | relaxations lost after a failed re-solve | killed | test_b2_the_phase_1_book_goes_through_the_dust_rule |
| P42 | solver lost after a failed re-solve | killed | test_b4_a_small_name_the_fund_holds_on_that_side_is_kept |
| P43 | a kept name counted as dust | SURVIVES |  |
| P44 | a left-over value of a missing variable is accepted | killed | test_p10_a_missing_variable_raises_even_with_an_old_value |
| P45 | zero beta for a one-name fund | killed | test_p6_a_fund_of_one_name_still_has_its_beta_cap |
| P48 | dust of a relaxed close-out not listed | killed | test_p9_a_relaxed_close_out_lists_its_dust |
| P53 | a relaxed report without its solver | killed | test_b2_the_phase_1_book_is_the_answer_when_no_solver_finishes_the_netting |
| P61 | other soft limits left out of a relaxed book's binding list | killed | test_p8_a_relaxed_report_still_says_what_binds_and_who_solved |
| Q01 | slack measured from the true limit | killed | test_t10e_the_largest_slack_comes_before_the_sum |
| Q02 | relaxed_to without its margin | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
| Q03 | relaxed_to with two margins | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
| Q04 | the stage-2 stage is never skipped | killed | test_p7_no_second_stage_when_no_style_needs_a_slack |
| Q05 | P-1 comes back | killed | test_p1_a_false_infeasible_in_the_second_stage_does_not_raise[style_first] |
| Q06 | no phase-1 fallback | killed | test_b2_the_phase_1_book_is_the_answer_when_no_solver_finishes_the_netting |
| Q07 | the fallback is not post-checked | killed | test_b2_a_phase_1_book_that_fails_the_post_check_keeps_the_book |
| Q08 | the fallback raises no alert | killed | test_b2_the_phase_1_book_is_the_answer_when_no_solver_finishes_the_netting |
| Q09 | the fallback names no solver | killed | test_b2_the_phase_1_book_is_the_answer_when_no_solver_finishes_the_netting |
| Q10 | OSQP scales although a wanted name is pinned | killed | test_t11_osqp_scales_the_book_without_the_dust |
| Q11 | no drop of unheld dust in a relaxed fund | killed | test_b4_in_a_relaxed_fund_a_small_name_not_held_is_dropped_without_a_solve |
| Q12 | a held small name is dropped as unheld | killed | test_b4_a_held_small_name_stays_even_when_dropping_it_would_pass |
| Q13 | an unheld name of no holding is not dropped | killed | test_b4_in_a_relaxed_fund_a_small_name_not_held_is_dropped_without_a_solve |
| Q14 | no fallback to the request | killed | test_b5_a_request_that_needs_its_dust_is_the_answer[hard] |
| Q15 | the request is returned without its post-check | killed | test_t11_a_kept_book_reports_no_dust |
| Q16 | dust_gross from the pods' own books | killed | test_b7_dust_gross_does_not_count_what_an_adv_cap_took |
| Q17 | the empty book's slack from the true limit | killed | test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve[weights] |
```

P25 hangs in the whole run (a test that runs before the direct one never ends, so CI would time out); against
its direct test alone it is killed:

```
control (unmodified copy): 784 passed, 11 warnings in 29.43s
faults: 1; killed: 1

| Fault | What | Result | First test that failed |
|---|---|---|---|
| P25 | a second level-2 pass forgets the pins | killed | test_p3_several_dust_passes_each_pinning_what_the_last_left |
```
