control (unmodified copy): 268 passed, 6 warnings in 6.32s
copy imported from: /tmp/claude-501/fault/copies/0/src/atlas/portfolio/optimizer.py
faults: 56; SURVIVES: 2, killed: 54

| Fault | What | Result | First test that failed |
|---|---|---|---|
| L01 | held pod gets its mu | killed | test_l1_a_held_pod_ignores_any_mu_and_a_shrink_only_name_any_view |
| L02 | nothing is shrink-only | killed | test_l1_a_held_pod_with_slack_caps_comes_back_unchanged_exactly |
| L03 | unlisted held name free | killed | test_l1_a_held_pod_with_slack_caps_comes_back_unchanged_exactly |
| L04 | shrink-only keeps its mu | killed | test_l1_a_held_pod_ignores_any_mu_and_a_shrink_only_name_any_view |
| L05 | closed names stay | killed | test_l1_exits_and_unmodelled_names_are_closed |
| L06 | unmodelled not closed | killed | test_l1_exits_and_unmodelled_names_are_closed |
| L07 | zero budget solved | killed | test_l1_a_zero_budget_closes_without_a_solve |
| L08 | weight pod scaled up | SURVIVES |  |
| L09 | weight pod no vol scale | killed | test_l1_a_weight_pod_is_scaled_down[vol] |
| L10 | weight pod no gross scale | killed | test_l1_a_weight_pod_is_scaled_down[gross] |
| L11 | mandate not passed | killed | test_l1_the_mandate_binds_a_view_pod[max_gross] |
| L12 | no costs | killed | test_l1_a_held_pod_with_slack_caps_comes_back_unchanged_exactly |
| L13 | costs not doubled | killed | test_l1_costs_use_the_config_and_the_horizon |
| L14 | horizon ignored | killed | test_l1_costs_use_the_config_and_the_horizon |
| L15 | no borrow | killed | test_l1_costs_use_the_config_and_the_horizon |
| L16 | no tie break | killed | test_l1_costs_use_the_config_and_the_horizon |
| L17 | tie break 1e-3 | killed | test_l1_the_tie_break_is_1e_6 |
| L18 | failed pod goes flat | killed | test_l1_a_pod_whose_solvers_all_fail_keeps_its_book_and_the_others_go_on |
| L19 | failed pod applies exits | killed | test_l1_a_pod_whose_solvers_all_fail_keeps_its_book_and_the_others_go_on |
| L20 | pod vol budget linear | killed | test_l1_a_view_pod_sits_at_its_vol_budget |
| N01 | t_eff is fund target | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| N02 | no netting box | killed | test_l2_when_only_the_beta_cap_binds_the_book_is_the_projection |
| N03 | no turnover offset | killed | test_l2_the_closing_trades_of_dropped_names_use_up_turnover |
| N04 | never skip the solve | killed | test_l1_a_weight_pod_is_never_scaled_up_and_needs_no_solve |
| N05 | euclidean | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[CLARABEL] |
| N06 | pinned trade not in factor term | killed | test_l2_a_pinned_short_still_counts_in_the_tracking_error |
| N07 | OSQP does not scale | killed | test_l2_osqp_scales_its_qp_book_to_the_vol_target |
| N08 | OSQP shortcut off | killed | test_l2_osqp_scales_the_sum_without_a_solve_when_only_vol_breaks |
| N09 | shortcut on any breach | killed | test_a_fund_whose_solvers_all_fail_keeps_its_book |
| N10 | OSQP keeps the cone | killed | test_l2_osqp_scales_its_qp_book_to_the_vol_target |
| N11 | failed netting returns the sum | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| N12 | kept book is the sum | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| N13 | kept pod books are level 1 | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| N14 | kept targets attributed | SURVIVES |  |
| N15 | kept reports closed | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| N16 | exits not named | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| N17 | kept not logged | killed | test_an_infeasible_fund_keeps_its_book_and_logs_an_error |
| A01 | attribution pro rata over all | killed | test_attribution_shares_the_cut_among_the_same_side |
| A02 | opposite side lost | killed | test_attribution_shares_the_cut_among_the_same_side |
| A03 | mirrored side wrong | killed | test_attribution_shares_the_cut_among_the_same_side |
| I01 | model today allowed | killed | test_each_bad_input_raises_before_any_solve[model_today] |
| I02 | age limit off by one | killed | test_a_model_30_sessions_old_passes |
| I03 | later market allowed | killed | test_each_bad_input_raises_before_any_solve[market_later] |
| I04 | older market allowed | killed | test_each_bad_input_raises_before_any_solve[market_older] |
| I05 | later proposal allowed | killed | test_each_bad_input_raises_before_any_solve[proposal_later] |
| I06 | nav not checked | killed | test_a_bad_nav_raises_even_when_there_is_nothing_to_solve |
| I07 | horizon below 1 ok | killed | test_each_bad_input_raises_before_any_solve[horizon_below_1] |
| I08 | duplicate pods ok | killed | test_each_bad_input_raises_before_any_solve[the_same_pod_twice] |
| I09 | any status in | killed | test_each_bad_input_raises_before_any_solve[outcome_status] |
| C01 | no level binding | killed | test_a_failed_solver_is_logged_with_its_level_and_pod |
| C02 | no level 2 binding | killed | test_a_failed_solver_is_logged_with_its_level_and_pod |
| C03 | input alerts dropped | killed | test_l1_input_alerts_are_reported_with_their_pod |
| C04 | pods unsorted | killed | test_two_runs_are_bit_identical |
| R01 | turnover only over fund names | killed | test_l1_exits_and_unmodelled_names_are_closed |
| R02 | beta of nothing | killed | test_the_report_carries_the_run_numbers |
| R03 | no pod binding | killed | test_l1_a_view_pod_sits_at_its_vol_budget |

Run of 56 faults on 268 tests, then one more test and N14 re-run alone (killed). **L08 survives:**
equivalent, since any factor at or above 1 takes the unscaled branch.
