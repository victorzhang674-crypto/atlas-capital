# Task 13 fault proof: the budget tests can fail

The budget tests passed on their first run (the code was already fast), so they had no red step.
6 faults in throwaway copies, against `test_optimizer.py -k 500`.

```
control (unmodified copy): 5 passed, 543 deselected in 4.03s
faults: 6; killed: 6

| Fault | What | Result | First test that failed |
|---|---|---|---|
| F01 | optimize takes 3.1 s | killed | test_optimize_500_names_under_3s |
| F02 | solve_mvo takes 3.1 s | killed | test_optimize_500_names_under_3s |
| F03 | no dust anywhere | killed | test_optimize_500_names_under_3s |
| F04 | a world that asks for fewer than 500 names | killed | test_t13_the_pods_ask_for_all_500_stocks_and_hold_a_book_of_gross_about_one_and_a_half |
| F05 | a turnover-infeasible book is not relaxed | killed | test_optimize_500_names_turnover_infeasible_under_3s |
| F06 | SCS gets a useless iteration cap | killed | test_t13_scs_alone_solves_the_500_names |
```
