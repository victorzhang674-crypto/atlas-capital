control (unmodified copy): 458 passed, 6 warnings in 40.03s
copy imported from: /tmp/claude-501/fault/copies/0/src/atlas/portfolio/optimizer.py
faults: 23; killed: 23

| Fault | What | Result | First test that failed |
|---|---|---|---|
| Q03 | osqp drops adv too | killed | test_task7_name_caps_bind_for_the_other_solvers_alone[adv_long-OSQP] |
| G17 | fund-level pinned names keep turnover offset out | killed | test_task7_a_pinned_held_name_uses_up_turnover_in_the_solve |
| F51 | dropping style drops single_short | killed | test_dropping_a_family_removes_only_that_family |
| F51b | dropping turnover drops single_short | killed | test_the_margin_on_caps |
| S01 | no beta_min | killed | test_task7_every_family_binds[beta_min] |
| S02 | no beta_max | killed | test_task7_every_family_binds[beta_max] |
| S03 | no sector | killed | test_task7_every_family_binds[sector_long] |
| S04 | sector one-sided | killed | test_task7_every_family_binds[sector_short] |
| S05 | no soft limits | killed | test_task7_every_family_binds[style_long] |
| S06 | soft limits ignore drop | killed | test_task7_every_family_binds[style_long] |
| S07 | soft limits no margin | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| S08 | relaxed ignored | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| S09 | sector no margin | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| S10 | beta no margin | killed | test_the_new_families_take_the_margin_and_a_relaxed_value |
| S11 | turnover without offset | killed | test_task7_a_pinned_held_name_uses_up_turnover_in_the_solve |
| S12 | turnover without w0 | killed | test_task7_every_family_binds[turnover] |
| S13 | style one-sided | killed | test_task7_every_family_binds[style_short] |
| S14 | only the first style | killed | test_task7_every_family_binds[style_long] |
| S15 | one shared style entry | killed | test_task7_every_family_binds[style_long] |
| S16 | sector matrix leaves ETFs out | killed | test_task7_every_family_binds[sector_long] |
| S17 | unclassified treated as a sector | killed | test_a_model_without_sectors_has_no_sector_constraint |
| S18 | beta_max uses beta_min band | killed | test_task7_every_family_binds[beta_max] |
| S19 | solver gets soft cap twice as wide | killed | test_task7_every_family_binds[style_long] |
