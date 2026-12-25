control (unmodified copy): 572 passed, 6 warnings in 10.23s
faults: 8; killed: 8

| Fault | What | Result | First test that failed |
|---|---|---|---|
| D01 | no shortfall alert | killed | test_t9_pods_that_offset_leave_the_fund_short_of_the_target_and_say_so |
| D02 | alert whatever the pods add up to | killed | test_l1_a_weight_pod_drops_unmodelled_targets |
| D03 | alert whatever the fund vol | killed | test_t9_one_pod_hits_the_target[1.0] |
| D04 | pod vols added linearly | killed | test_t9_a_mixed_day_adds_up_to_the_hand_value |
| D05 | no tolerance | killed | test_t9_pods_that_offset_leave_the_fund_short_of_the_target_and_say_so |
| D06 | wide tolerance | killed | test_one_solver_falling_back_is_no_alert |
| D07 | fund cap inward 1 percent | killed | test_l2_when_only_vol_binds_the_book_is_the_sum_scaled[OSQP] |
| D08 | pod budget 1 percent low | killed | test_l1_a_view_pod_sits_at_its_vol_budget |
