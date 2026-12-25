# Task 11 fault proof (33 faults, throwaway copies under $TMPDIR)

Runner: `fault-proof.py.txt` with `faults.json`, over `test_optimizer.py` and `test_constraints.py`.

- First run (34 faults): 7 survivors (F01, F06, F09, F12, F19, F20, F28). F12 ("a dust name that
  stayed is listed as dropped") was equivalent, because every dropped name is pinned at 0: the
  redundant filter was removed from the code and the fault from the list. Tests were added for the
  other six.
- Second full run (below): 32 killed, F09 still alive. Its test was made to assert the list of
  dropped names, and F09 was run again (last block): killed.

No survivor remains.

```
control (unmodified copy): 732 passed, 7 warnings in 15.82s
faults: 33; SURVIVES: 1, killed: 32

| Fault | What | Result | First test that failed |
|---|---|---|---|
| F01 | a weight at the minimum counts as dust | killed | test_t11_a_weight_exactly_at_the_minimum_stays |
| F02 | only long names are dust | killed | test_t11_a_pairs_sleeve_scaled_down_loses_every_leg |
| F03 | no dust pass at level 1 | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F04 | level 1 does not re-solve, it only zeroes | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F05 | a failed level-1 re-solve is not reported | killed | test_t11_a_level_1_re_solve_that_fails_keeps_the_pod_book |
| F06 | level-1 re-solve attempts not reported | killed | test_t11_each_level_1_solve_is_listed_and_every_pass_keeps_the_earlier_pins |
| F07 | level-1 lost gross not counted | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F08 | level-1 dust names not remembered | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F09 | a second level-1 pass forgets the earlier pins | SURVIVES |  |
| F10 | no pre-solve drop at level 2 | killed | test_t11_a_small_netted_name_is_dropped_without_a_solve |
| F11 | the pre-solve dust is not listed | killed | test_t11_a_small_netted_name_is_dropped_without_a_solve |
| F13 | no dust loop at level 2 | killed | test_t11_dust_the_netting_solve_leaves_is_pinned_and_solved_again |
| F14 | the loop's names are not listed | killed | test_t11_dust_the_netting_solve_leaves_is_pinned_and_solved_again |
| F15 | a failed netting re-solve is not reported | killed | test_t11_a_netting_re_solve_that_fails_keeps_the_book_and_the_name |
| F16 | netting re-solve attempts not reported | killed | test_t11_dust_the_netting_solve_leaves_is_pinned_and_solved_again |
| F17 | a failed netting re-solve keeps the book | killed | test_t11_a_netting_re_solve_that_fails_keeps_the_book_and_the_name |
| F18 | the netting alerts are dropped | killed | test_t11_a_netting_re_solve_that_fails_keeps_the_book_and_the_name |
| F19 | the re-solve ignores the relaxed limits | killed | test_t11_a_dust_re_solve_keeps_the_relaxed_limits |
| F20 | the OSQP shortcut ignores the pinned dust | killed | test_t11_osqp_scales_the_book_without_the_dust |
| F21 | dust_gross ignores level 2 | killed | test_t11_a_small_netted_name_is_dropped_without_a_solve |
| F22 | dust_gross counts the whole level-1 weight, not what the pod gave up | killed | test_t11_netting_creates_dust_that_is_dropped_and_listed |
| F23 | the alert share is of the gross after dust | killed | test_t11_the_dust_alert_is_above_its_share_of_the_pods_gross[0.21-False] |
| F24 | no dust alert | killed | test_t11_a_pairs_sleeve_scaled_down_loses_every_leg |
| F25 | the dust alert ignores the share | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F26 | level-1 dust not in the report's list | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F27 | level-2 dust not in the report's list | killed | test_t11_a_small_netted_name_is_dropped_without_a_solve |
| F28 | a name still in the book is listed as dust | killed | test_t11_level_1_dust_another_pod_holds_is_not_listed |
| F29 | dust_kept not reported | killed | test_t11_a_netting_re_solve_that_fails_keeps_the_book_and_the_name |
| F30 | a kept book reports dust | killed | test_t11_a_kept_book_reports_no_dust |
| F31 | an unknown short that is dust is listed as covered | killed | test_t11_a_short_of_unknown_shortability_that_is_dust_is_not_listed_as_covered |
| F32 | the report drops dust | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F33 | the report drops dust_gross | killed | test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap |
| F34 | no dust word in the level-1 alerts | killed | test_t11_a_level_1_re_solve_that_fails_keeps_the_pod_book |
```

F09 after the test was strengthened:

```
control (unmodified copy): 732 passed, 7 warnings in 15.84s
faults: 1; killed: 1

| Fault | What | Result | First test that failed |
|---|---|---|---|
| F09 | a second level-1 pass forgets the earlier pins | killed | test_t11_each_level_1_solve_is_listed_and_every_pass_keeps_the_earlier_pins |
```
