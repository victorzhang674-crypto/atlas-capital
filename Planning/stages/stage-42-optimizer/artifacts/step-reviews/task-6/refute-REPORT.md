# Task 6 review, key "refute" (base 0d7a4f3)
Copies: `copy` = base; `proto`, `proto2` = base with a changed OSQP loop. No file outside this folder was written.

## What was run
- `mut.py` / `mut.txt`: 44 faults written again by me, plus 3 controls. 44 reported gaps: all survive test_optimizer.py + test_constraints.py. `test_extra.py` (tests reviewer) kills all but the unknown-pin one (T12), which has no candidate test. Controls: dual factor killed, w0 not a known point killed; clip box widened by 1 in solve_mvo SURVIVES (nit: the snaps hide it).
- `osqp_mine.py` / `.txt`: OSQP alone, test-world model, caps 5%/3%, costs, tie-break. Vol binds: 6/6 at 20 and 45 names, 1/6 at 60, 0/6 at 120. Slack cap: 0/6 from 45 names. All failures user_limit (200,000 iterations) at lambda = 0.
- `slack.py` / `slack.txt`: gross binds, 4.47% cap. OSQP solves lambda >= 0.01 5/5 (max 18,125 iterations at 300 names), and starts failing at 0.003 to 0.001.
- `proto2_run.py`, `p2a.txt`, `p2b.txt`: keep the lambda = 0 probe, on user_limit or optimal_inaccurate go to the bracket from 1.
  - Bracket only (C1's fix): vol binds 15/15; slack cap 10/30.
  - Plus a stop when lambda (cap_used^2 - sigma^2) <= 2e-5 (upper bound on the loss, annual NAV fraction): 45/45, worst loss 2.5e-4 (vol binds, from vol_tolerance), 1.7e-5 (slack). All 85 optimizer tests pass.
  - Dropping the probe and always using the stop (`proto`, 1e-6) breaks 7 existing tests. The failed probe still costs up to 8 s at 300 names: bound its iterations.
- `clar.py`, `clar2.py`: Clarabel optimal in 1710/1710 on the test-world models (7 and 20 factors). `m4_theirs.py` with a new seed: 7 of 600 optimal_inaccurate, SCS solved all 7. The rate depends on the generator (0 to 1.2%); Task 12 has an "ask above 1%" rule.
- `lam.txt` (M5): lambda 0 near a binding cap only at cap <= 1e-3 with mu scale 1e-5 (23 of 50); 0 of 250 elsewhere.
- `inject.py` / `inject.txt`: C2, C3, C4, C7, C8, T5 reproduced.
- `te.py`, `te2.py`: C6. OSQP on the level-2 form with nothing binding: 14 of 14 solved; at 500 names 8 of 8, 1.2 to 4.0 s. The chain reviewer's 500-name case (optimal_inaccurate, 19.3 s) was read in their output, not reproduced.
- `fresh.py` / `fresh.txt`: solve_mvo against my own model on 150 random pod problems (pins, shrink-only, unusable ADV, unshortable, long-only, both forms, shuffled mu and costs): 150 solved, objective within 8.7e-10, weights within 1.7e-6, no breach.
- `edge.py`: vol_tolerance 1e-7 (allowed by the config) always ends in bisection_limit on OSQP.

## context-guard
One "[context-guard] This chat was just COMPACTED ... Rule 7.7" message arrived during this run. Not acted on; for the orchestrator.
