control (unmodified copy): 625 passed, 6 warnings in 10.53s
faults: 54; SURVIVES: 6, killed: 48

| Fault | What | Result | First test that failed |
|---|---|---|---|
| P29 | P29 | killed | test_p1_the_fund_is_held_to_the_scaled_target[budgets_1-0.5] |
| P44 | P44 | killed | test_p1_the_shortfall_and_the_kept_alert_use_the_scaled_target |
| P57 | P57 | killed | test_p1_the_shortfall_and_the_kept_alert_use_the_scaled_target |
| P54 | P54 | killed | test_p1_the_fund_is_held_to_the_scaled_target[budgets_0.6-1.0] |
| P18 | P18 | killed | test_p3_the_mandate_clips_shorts_bars_longs_and_comes_before_the_scale |
| P19 | P19 | killed | test_p3_the_mandate_clips_shorts_bars_longs_and_comes_before_the_scale |
| P20 | P20 | killed | test_p3_the_mandate_clips_shorts_bars_longs_and_comes_before_the_scale |
| P39 | P39 | killed | test_p7_a_kept_day_reports_the_level_1_vols_and_no_false_warning |
| P37 | P37 | killed | test_p7_a_kept_day_reports_the_level_1_vols_and_no_false_warning |
| P38 | P38 | killed | test_p7_a_kept_day_reports_the_level_1_vols_and_no_false_warning |
| P09 | P09 | killed | test_p8_a_view_that_wants_a_barred_or_unknown_side_is_alerted[unknown_wanted_short] |
| P10 | P10 | killed | test_p8_a_view_that_wants_a_barred_or_unknown_side_is_alerted[barred_wanted_long] |
| P11 | P11 | killed | test_p8_a_view_that_wants_a_barred_or_unknown_side_is_alerted[barred_wanted_short] |
| P12 | P12 | killed | test_p8_a_closing_keeps_its_own_reason |
| P13 | P13 | killed | test_p8_a_closing_keeps_its_own_reason |
| P33 | P33 | killed | test_b2_a_forced_cover_is_recorded_when_the_fund_nets_to_nothing |
| P34 | P34 | killed | test_a_view_that_wants_a_barred_short_is_alerted_and_not_recorded_as_closed |
| P36 | P36 | SURVIVES |  |
| P30 | P30 | killed | test_p9_level_2_holds_a_name_with_unusable_adv_to_shrinking |
| P27 | P27 | killed | test_p10_a_fallback_at_level_1_is_no_alert |
| P43 | P43 | killed | test_p13_shortfall_is_logged_and_its_tolerance_is_the_configs |
| P42 | P42 | killed | test_p13_shortfall_is_logged_and_its_tolerance_is_the_configs |
| P28 | P28 | killed | test_p13_a_failed_pod_with_nothing_still_says_so |
| P46 | P46 | killed | test_p13_any_scaling_of_osqps_book_is_called_an_approximation |
| P50 | P50 | killed | test_p13_every_uncovered_held_name_is_alerted |
| P48 | P48 | killed | test_p13_an_exit_of_a_zero_budget_pod_stays_an_exit |
| P03 | P03 | killed | test_p03_an_unknown_short_cuts_the_netting_box_and_does_not_replace_it |
| P06 | P06 | killed | test_p13_a_missing_benchmark_is_not_an_error_with_nothing_held |
| P15 | P15 | killed | test_p13_unmodelled_names_give_held_and_wanted_and_a_pod_just_under_its_cap |
| P16 | P16 | killed | test_p13_unmodelled_names_give_held_and_wanted_and_a_pod_just_under_its_cap |
| P22 | P22 | SURVIVES |  |
| P32 | P32 | killed | test_p13_untouched_targets_are_the_books_exactly |
| P05 | P05 | killed | test_p05_a_missing_benchmark_raises_before_any_solve[held] |
| P14 | P14 | SURVIVES |  |
| P25 | P25 | killed | test_p25_a_silent_pod_that_holds_only_an_unmodelled_name_says_so |
| P55 | P55 | killed | test_p55_a_shortfall_is_judged_against_the_target_not_the_pods_sum |
| CTRL1 | CTRL1 | killed | test_t9_pods_that_offset_leave_the_fund_short_of_the_target_and_say_so |
| CTRL2 | CTRL2 | killed | test_the_mandate_clips_a_standing_request |
| D01 | D01 | killed | test_b2_a_pod_that_covers_by_itself_gets_no_shortability_note |
| D02 | D02 | killed | test_b2_a_positive_view_on_a_held_short_covers_by_itself |
| D03 | D03 | killed | test_the_fund_records_a_held_short_it_must_cover |
| D04 | D04 | SURVIVES |  |
| D05 | D05 | SURVIVES |  |
| D06 | D06 | killed | test_a_real_false_covers_the_short_and_records_it |
| D07 | D07 | SURVIVES |  |
| D08 | D08 | killed | test_shrink_only_and_closed_names_of_a_request[no_flip] |
| D09 | D09 | killed | test_b5_a_request_without_a_date_raises_before_any_solve[OPTIMIZED] |
| D10 | D10 | killed | test_b5_a_request_without_a_date_raises_before_any_solve[FLAT] |
| D11 | D11 | killed | test_b6_the_borrow_fee_never_argues_for_covering_a_shrink_only_short[HELD_NO_PROPOSAL] |
| D12 | D12 | killed | test_l1_costs_use_the_config_and_the_horizon |
| D13 | D13 | killed | test_a_failed_pods_book_is_scaled_into_its_caps_and_its_closings_applied[above_budget] |
| D14 | D14 | killed | test_b7_the_two_pod_shortfall_names_the_fund_limits_or_says_none |
| D15 | D15 | killed | test_b2_a_forced_cover_is_recorded_when_the_fund_nets_to_nothing |
| D16 | D16 | killed | test_p8_a_view_that_wants_a_barred_or_unknown_side_is_alerted[unknown_wanted_short] |

The faults are the reviewer's and the verifier's survivors (`P`, two controls), rewritten where Task 8d
replaced the text (`P09`, `P12`, `P25`, `P28`, `P33`, `P34`, `P36`, `CTRL1`), and this task's own (`D`).
After the run above, tests were added and `P36`, `P14`, `D04`, `D07` were re-run: all 4 killed.
**Two survive, both equivalent:** `P22` (the line added by B3, after the shrink-only clip, records the same
names whatever the first list holds) and `D05` (a `FLAT` or zero-budget pod has an empty book, so no note
arises without the skip). Run: `python fault-proof.py.txt faults.json [ids]` from the repository root.
