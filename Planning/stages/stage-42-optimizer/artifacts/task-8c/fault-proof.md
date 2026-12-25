control (unmodified copy): 560 passed, 6 warnings in 9.93s
faults: 22; SURVIVES: 1, killed: 21

| Fault | What | Result | First test that failed |
|---|---|---|---|
| C01 | cap is the old t_eff | killed | test_s1_two_quiet_correlated_pods_are_left_alone_over_ten_calls |
| C02 | cap twice the target | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| C03 | standing not clipped to max_weight | killed | test_the_mandate_clips_a_standing_request |
| C04 | standing ignores sides | killed | test_the_mandate_clips_a_standing_request |
| C05 | mandate closing not recorded | killed | test_the_mandate_clips_a_standing_request |
| C06 | uncovered name not alerted | killed | test_a_held_name_the_request_leaves_out_is_closed_and_named |
| C07 | uncovered not closed | killed | test_a_weight_pods_held_name_left_out_is_not_proposed |
| C08 | no shrink-only clip | killed | test_shrink_only_and_closed_names_of_a_request[weights_no_growth] |
| C09 | shrink-only clip upper only | SURVIVES |  |
| C10 | scale not applied | killed | test_l1_a_weight_pod_is_scaled_down[vol] |
| C11 | standing reported as weights | killed | test_a_standing_request_follows_the_regime_scalar[1.0] |
| C12 | standing closed names kept | killed | test_a_weight_pod_drops_a_closed_name_that_is_also_in_its_weights |
| C13 | failed pod not scaled | killed | test_a_failed_pods_book_is_scaled_into_its_caps_and_its_closings_applied[above_budget] |
| C14 | failed pod keeps its closings | killed | test_l1_a_pod_whose_solvers_all_fail_keeps_its_book_and_the_others_go_on |
| C15 | failed pod scale unsaid | killed | test_a_failed_pods_book_is_scaled_into_its_caps_and_its_closings_applied[above_budget] |
| C16 | failed pod no gross cap | killed | test_a_failed_pod_is_scaled_to_its_gross_cap |
| C17 | kept pod_books are the current ones | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| C18 | silent pod not alerted | killed | test_a_silent_pod_buys_nothing_when_room_is_freed_and_says_so |
| C19 | silent alert doubles the builder's | killed | test_an_alert_of_the_builder_replaces_the_default_one |
| C20 | silent alert without a book | killed | test_a_silent_pod_buys_nothing_when_room_is_freed_and_says_so |
| C21 | standing needs no weights | killed | test_a_standing_request_needs_weights_and_its_date_is_checked |
| C22 | standing treated as held | killed | test_net_max_shares_the_cut_the_same_way_on_every_call |

`C09` survived this run; two no-flip cases were added and it was re-run alone: killed. Run:
`python fault-proof.py.txt faults.json [ids]` from the repository root.
