control (unmodified copy): 532 passed, 6 warnings in 9.09s
faults: 144; SURVIVES: 7, killed: 137

| Fault | What | Result | First test that failed |
|---|---|---|---|
| T01 | every pod gets the first pod's vol budget | SURVIVES |  |
| T02 | every pod gets the last pod's vol budget | SURVIVES |  |
| T03 | level 2 takes the pod sum as w0 | killed | test_l1_exits_and_unmodelled_names_are_closed |
| T04 | level 2 ignores held names' w0 (all at 0) | killed | test_a_data_gap_covers_no_short_and_says_which |
| T05 | turnover offset counts names that stay too | killed | test_t1_optimize_enforces_every_family_at_level_2[turnover] |
| T06 | level 2 solver misses sector | killed | test_t1_optimize_enforces_every_family_at_level_2[sector:Energy] |
| T07 | level 2 solver misses style | killed | test_t1_optimize_enforces_every_family_at_level_2[style:momentum] |
| T08 | level 2 solver misses net_min | killed | test_t1_optimize_enforces_every_family_at_level_2[net_min] |
| T09 | level 2 solver misses net_max | killed | test_l2_only_shrinks_toward_the_sum |
| T10 | level 2 solver misses beta_min | killed | test_t1_optimize_enforces_every_family_at_level_2[beta_min] |
| T11 | level 2 solver misses beta_max | killed | test_t1_optimize_enforces_every_family_at_level_2[beta_max] |
| T12 | level 2 solver misses single_long | killed | test_t1_optimize_enforces_every_family_at_level_2[single_long:S000] |
| T13 | level 2 solver misses single_short | killed | test_t1_optimize_enforces_every_family_at_level_2[single_short:S000] |
| T14 | level 2 solver misses adv | killed | test_t1_optimize_enforces_every_family_at_level_2[adv:S000] |
| T15 | level 2 solver misses turnover | killed | test_t1_optimize_enforces_every_family_at_level_2[turnover] |
| T16 | level 2 solver misses gross | killed | test_l2_only_shrinks_toward_the_sum |
| T17 | level 2 post-check removed | killed | test_t3_level_2_post_checks_what_a_solver_says_is_optimal |
| T18 | all names pinned: breach not checked | killed | test_t3_when_every_name_is_pinned_the_empty_book_is_still_checked |
| T19 | level 2 has no known points (a false infeasible is believed) | killed | test_t3_a_false_infeasible_at_level_2_goes_on_to_the_next_solver |
| T20 | level 2 snaps to w0 instead of s | killed | test_t6_the_netting_box_is_what_keeps_a_name_from_growing_or_flipping |
| T21 | sums below _ZERO_TOL are kept | killed | test_t9_offsetting_names_that_still_need_a_solve_stay_finite |
| T22 | OSQP level 2 scales to t_eff without the margin | killed | test_l2_osqp_scales_inside_the_margin |
| T23 | weight pod: product of the two scales, not the smaller | killed | test_a_weight_pod_over_both_caps_takes_the_smaller_factor |
| T24 | weight pod ignores its exits | killed | test_a_weight_pod_drops_a_closed_name_that_is_also_in_its_weights |
| T25 | report gross is the signed sum | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T26 | report net is the gross | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T27 | report gross of the pod sum, not the fund book | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| T28 | report net of the pod sum, not the fund book | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| T29 | report beta of absolute weights | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T30 | report beta of the pod sum, not the fund book | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T31 | pod_vols are of pod_targets, not pod_books | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T32 | kept fund reports level-1 pod_vols | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| T33 | pod_risk_aversion of the wrong pod | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| T34 | level-1 alert names the first pod | killed | test_every_unmodelled_name_is_alerted_with_its_weight |
| T35 | input alert names the first pod | killed | test_t8_each_pods_alerts_caps_closings_and_views_are_its_own |
| T36 | pod binding names the first pod | killed | test_t8_each_pods_alerts_caps_closings_and_views_are_its_own |
| T37 | kept alert lists every closed name as an exit | killed | test_the_kept_book_alert_names_the_refused_closings_by_pod_and_reason |
| T38 | kept alert always blames the solvers | killed | test_the_kept_book_alert_names_the_refused_closings_by_pod_and_reason |
| T39 | a later book is allowed when there is no proposal | killed | test_each_bad_input_raises_before_any_solve[held_later_book] |
| T40 | mu not checked by optimize | killed | test_each_bad_input_raises_before_any_solve[second_mu_nan] |
| T41 | book not checked by optimize | killed | test_each_bad_input_raises_before_any_solve[second_book_inf] |
| T42 | model age limit hard-coded | killed | test_t12_the_model_age_limit_and_the_borrow_aversion_come_from_the_config |
| T43 | only the first pod is checked | killed | test_each_bad_input_raises_before_any_solve[held_later_book] |
| T44 | HELD_NO_USABLE_VIEW and HELD_STALE_WEIGHTS trade on mu | killed | test_t12_every_held_status_ignores_mu[HELD_STALE_WEIGHTS] |
| T45 | borrow_aversion ignored | killed | test_t12_the_model_age_limit_and_the_borrow_aversion_come_from_the_config |
| T46 | netting objective not scaled by the variance | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| T47 | no specific risk in the tracking error | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| T48 | pinned factor sign | killed | test_l2_a_pinned_short_still_counts_in_the_tracking_error |
| T49 | attribution: opposite side sign | killed | test_attribution_shares_the_cut_among_the_same_side |
| T50 | netted book's binding limits read on the sum | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| T51 | relaxed turnover given without the margin | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| T52 | sector with a single name is not capped (solver) | killed | test_t1_optimize_enforces_every_family_at_level_2[sector:Energy] |
| T53 | binding tolerance 1e-3 | killed | test_h_lambda_is_zero_only_beyond_the_binding_tolerance[2e-05-True] |
| T54 | relaxed value of one style is used for every style | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| T55 | beta row on absolute weights | killed | test_l2_against_an_active_set_oracle |
| T56 | soft margin outward for styles | killed | test_task7_every_family_binds[style_long] |
| T57 | target_vol reported as the fund target | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| T58 | netting failures logged as mvo | killed | test_a_failed_solver_is_logged_with_its_level_and_pod |
| T59 | pod_vol_budgets reported unsquared (b x t) | killed | test_l1_a_view_pod_sits_at_its_vol_budget |
| T60 | one pod's failure keeps the unmodelled name's reason only for itself: level-1 kept book not cut to known | killed | test_l1_a_pod_whose_solvers_all_fail_keeps_its_book_and_the_others_go_on |
| T61 | a level-1 alert is not logged | killed | test_t8_the_alerts_are_logged_and_a_kept_fund_with_a_capped_pod_names_no_binding |
| T62 | attempts of level 1 not reported | killed | test_one_solver_falling_back_is_no_alert |
| T63 | fund weights drop names below _SNAP_TOL... rounding to 1e-6 | killed | test_t12_a_held_name_below_a_millionth_stays_in_the_book |
| U01 | level 2, every solver form misses gross | killed | test_l1_two_pods_share_no_variable |
| U02 | level 2, every solver form misses net_min | killed | test_l1_the_mandate_binds_a_view_pod[short_only] |
| U03 | level 2, every solver form misses net_max | killed | test_l1_the_mandate_binds_a_view_pod[long_only] |
| U04 | level 2, every solver form misses beta_min | killed | test_t1_optimize_enforces_every_family_at_level_2[beta_min] |
| U05 | level 2, every solver form misses beta_max | killed | test_l2_when_only_the_beta_cap_binds_the_book_is_the_projection |
| U06 | level 2, every solver form misses single_long | killed | test_attribution_sums_to_the_fund_book_and_never_exceeds_level_one |
| U07 | level 2, every solver form misses single_short | killed | test_l1_two_pods_share_no_variable |
| U08 | level 2, every solver form misses sector | killed | test_l1_two_pods_share_no_variable |
| U09 | level 2, every solver form misses adv | killed | test_t1_optimize_enforces_every_family_at_level_2[adv:S000] |
| U10 | level 2, every solver form misses style | killed | test_t1_optimize_enforces_every_family_at_level_2[style:momentum] |
| U11 | level 2, every solver form misses turnover | killed | test_l2_the_closing_trades_of_dropped_names_use_up_turnover |
| V01 | level 2 has no gross limit at all (solver and post-check) | killed | test_a_fund_whose_solvers_all_fail_keeps_its_book |
| V02 | level 2 has no net_min limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[net_min] |
| V03 | level 2 has no net_max limit at all (solver and post-check) | killed | test_l2_against_an_active_set_oracle |
| V04 | level 2 has no beta_min limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[beta_min] |
| V05 | level 2 has no beta_max limit at all (solver and post-check) | killed | test_l2_when_only_the_beta_cap_binds_the_book_is_the_projection |
| V06 | level 2 has no single_long limit at all (solver and post-check) | killed | test_attribution_sums_to_the_fund_book_and_never_exceeds_level_one |
| V07 | level 2 has no single_short limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[single_short:S000] |
| V08 | level 2 has no sector_cap limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[sector:Energy] |
| V09 | level 2 has no adv_cap limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[adv:S000] |
| V10 | level 2 has no style_cap limit at all (solver and post-check) | killed | test_t1_optimize_enforces_every_family_at_level_2[style:momentum] |
| V11 | level 2 has no turnover_cap limit at all (solver and post-check) | killed | test_l2_the_closing_trades_of_dropped_names_use_up_turnover |
| W01 | pod_mu of the first view pod given to all | killed | test_t8_each_pods_alerts_caps_closings_and_views_are_its_own |
| W02 | pod_horizons of the first view pod given to all | killed | test_t8_each_pods_alerts_caps_closings_and_views_are_its_own |
| W03 | closed keeps one name per reason | killed | test_t8_each_pods_alerts_caps_closings_and_views_are_its_own |
| W05 | expected_vol is the vol target | killed | test_t5_the_report_numbers_are_those_of_the_fund_book |
| W06 | kept fund still enforces nothing: target_vol from current books | SURVIVES |  |
| W07 | fund single-name caps not applied at level 1 (view pods) | killed | test_l1_the_mandate_binds_a_view_pod[max_weight] |
| W08 | ADV cap not applied at level 1 | killed | test_t12_level_1_applies_the_adv_cap_and_shortability |
| W09 | shortability ignored at level 1 | killed | test_a_data_gap_covers_no_short_and_says_which |
| W10 | level 1 warns about a book that kept: status OPTIMIZED on failure hidden | killed | test_t8_the_failing_pod_sorts_second_and_is_the_one_named |
| W11 | the hedge pays: level 1 adds a base risk aversion | killed | test_l1_the_tie_break_is_1e_6 |
| N02 | no netting box (theirs, for the list of tests) | killed | test_l2_when_only_the_beta_cap_binds_the_book_is_the_projection |
| Y01 | short_allowed ignored at level 1 | killed | test_l1_the_mandate_binds_a_view_pod[long_only] |
| Y02 | long_allowed ignored at level 1 | killed | test_l1_the_mandate_binds_a_view_pod[short_only] |
| Y03 | max_weight ignored at level 1 | killed | test_l1_the_mandate_binds_a_view_pod[max_weight] |
| Y04 | binding limits of a kept fund: attempts lost | killed | test_a_fund_whose_solvers_all_fail_keeps_its_book |
| Y05 | market inputs of a later date compared with the model day | killed | test_each_bad_input_raises_before_any_solve[market_later] |
| Y06 | view horizons compared with 0 | killed | test_each_bad_input_raises_before_any_solve[horizon_below_1] |
| Y07 | the pods' order decides: attribution keeps the opposite side at the fund share | killed | test_attribution_shares_the_cut_among_the_same_side |
| Y08 | held shrink-only names get the view's horizon | killed | test_t12_a_shrink_only_name_with_a_stale_view_takes_the_held_horizon |
| Y09 | regime scalar reported as 1 | killed | test_the_report_carries_the_run_numbers |
| Y10 | kept: turnover against the pod sum | killed | test_l1_exits_and_unmodelled_names_are_closed |
| G01 | pod gross cap 1% too wide | killed | test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda |
| G02 | vol cap 1% too wide | killed | test_b_the_cap_form_and_its_effective_risk_aversion |
| G03 | turnover offset dropped by the builder | killed | test_l2_the_closing_trades_of_dropped_names_use_up_turnover |
| Z01 | turnover on w + w0 | killed | test_task7_every_family_binds[turnover] |
| Z02 | sector cap on the sector's gross, not its net | SURVIVES |  |
| Z03 | beta taken as 1 for every name (solver) | killed | test_task7_every_family_binds[beta_max] |
| Z04 | styles read in the wrong order (solver) | killed | test_soft_expressions_equal_the_numpy_measures_on_random_books |
| Z05 | sectors without the SPDRs, solver and check | killed | test_task7_every_family_binds[sector_long] |
| Z06 | SPY put in a sector | killed | test_symbols_are_sorted_and_etfs_map_to_sectors |
| Z07 | solver margin 2M on the soft limits | killed | test_the_cvxpy_form_of_turnover_and_styles_is_soft_expressions |
| Z08 | active_constraints uses the relaxed... reports sectors by abs only when long | killed | test_task7_every_family_binds[sector_short] |
| Z09 | net_max on gross (stricter) | killed | test_l2_against_an_active_set_oracle |
| Z10 | net_max on the long side only (stricter) | killed | test_l2_against_an_active_set_oracle |
| Z11 | beta_min on absolute exposures (stricter) | SURVIVES |  |
| Z12 | sector cap on the long side only plus short side (each side capped) | SURVIVES |  |
| Z13 | single_long 20% too tight | killed | test_i_osqp_stops_inside_the_cap_the_solver_is_given[0.5] |
| B01 | unknown treated as covered | killed | test_a_data_gap_covers_no_short_and_says_which |
| B02 | unknown free to short | killed | test_task7_every_family_binds[unknown_shortable] |
| B03 | unknown not post-checked | killed | test_the_fund_grows_no_short_of_unknown_shortability_and_says_so |
| B04 | no level-1 side notes | killed | test_a_held_name_on_a_barred_side_is_closed_as_mandate_side[mandate0-S001] |
| B05 | no side alerts | killed | test_a_data_gap_covers_no_short_and_says_which |
| B06 | no unmodelled note | killed | test_l1_a_weight_pod_drops_unmodelled_targets |
| B07 | closed not limited to held | killed | test_closed_lists_only_names_the_pod_holds |
| B08 | omitted weight name silent | killed | test_a_weight_pods_held_name_left_out_is_not_proposed |
| B09 | scaled pod not binding | killed | test_a_scaled_weight_pod_names_the_cap_that_set_its_scale[vol] |
| B10 | exact pod not binding | killed | test_a_weight_pod_on_both_caps_names_both_and_one_exactly_on_a_cap_does_too |
| B11 | tiny budget solved | killed | test_a_rounding_sized_budget_is_a_zero_budget[5.55e-17] |
| B12 | no symbol check | killed | test_each_bad_input_raises_before_any_solve[tiny_name] |
| B13 | blank pod ok | killed | test_each_bad_input_raises_before_any_solve[blank_pod] |
| B14 | blank reason ok | killed | test_each_bad_input_raises_before_any_solve[blank_reason] |
| B15 | no benchmark check | killed | test_each_bad_input_raises_before_any_solve[no_benchmark] |
| B16 | no level-2 notes | killed | test_the_fund_does_not_open_a_barred_short_a_weight_pod_wants |
| B17 | no level-2 closed | killed | test_the_fund_records_a_held_short_it_must_cover |
| B18 | no approximation alert | killed | test_l2_only_the_scaled_osqp_book_is_called_an_approximation |
| B19 | every OSQP book approximate | killed | test_l2_only_the_scaled_osqp_book_is_called_an_approximation |
| B20 | no vol line in kept alert | killed | test_the_kept_book_alert_says_the_vol_against_the_target |
| B21 | attribution skips below zero tol | killed | test_an_attribution_of_a_sum_below_zero_tol_adds_up |
| B22 | kept lambda reported | SURVIVES |  |

The faults are the reviewers' (`T`, `U`, `V`, `W`, `N`, `Y`, `G`, `Z`, from their scripts, rewritten where
Task 8b changed the text they replace) and this task's own (`B`). Left out: `W04` and `T64`, which
change `t_eff` (Task 8c). After the run above, tests were added and `T01`, `T02`, `Z02`, `Z11`, `Z12`
and `B22` were re-run: all 6 killed. **`W06` survives:** it changes `OptimizerReport.target_vol`, which
Task 8c removes. Run: `python fault-proof.py.txt faults.json [ids]` from the repository root.
