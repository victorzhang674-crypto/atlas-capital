# Task 6d item 1: the slack-cap stop does not always finish (executor, 2026-12-24)
Code: item 1 as planned, uncommitted. 95 of 96 optimizer tests pass.
Failing test: test_i_osqp_solves_a_large_pod_with_gross_binding_and_the_vol_cap_slack[60]
  risk_model(59, seed=1), mu = rng(2).normal(0, 0.1), PodMandate(max_gross=1.0, max_weight=0.05), cap 0.10,
  costs linspace(0.001,0.004), borrow 0.003, tie_break 1e-6.
Trace: probe user_limit; lambda 1 .. 0.0078 all optimal; at 0.0078 vol equals the lambda-0 vol (0.06256)
but lambda*(cap^2-sigma^2) = 4.8e-5 > 2e-5; lambda = 0.0039 (bound about 2.4e-5) ends user_limit at 200,000 iterations.
Sweep (slack-sweep.py.txt; 60 and 120 names, several limit and data sets, vol-slack cases only): 5 of 53 end user_limit:
  n=60: (seed 5, mu rng 51, scale .1), (1, 2, .1), (11, 12, .04), each cap .1 gross 1.0;
  n=120: (1, 2, .1) and (3, 31, .1), each cap .05 gross .5. (max_weight .05 throughout.)
All five fail safe. Every solved case is within 1.1e-8 of Clarabel's objective: the bound is loose.
The plan says the stop solved 30 of 30.
