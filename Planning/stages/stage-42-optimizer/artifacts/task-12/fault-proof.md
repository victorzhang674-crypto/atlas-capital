# Task 12 fault proof: what the two acceptance tests catch on their own

32 faults in `optimizer.py` and `constraints.py`, each in a throwaway copy under $TMPDIR, run against
`test_property_every_constraint_is_honoured` and `test_random_problems_are_mostly_solved` only
(Hypothesis shrinking off in the copies: only pass or fail matters).

First run: 29 killed. F13 showed that the property's dust assertion was vacuous (`dust_kept` is by
definition every small weight): it now also needs the "dust kept" alert. F17 showed that the
generator clipped every standing request to its mandate: it no longer does. F16 as first written
was equivalent (the `scale >= 1.0` shortcut ignores a factor above 1) and was replaced by one that
really scales up. The run below is the final one.

```
control (unmodified copy): 2 passed, 541 deselected in 12.56s
faults: 32; killed: 32

| Fault | What | Result | First test that failed |
|---|---|---|---|
| F01 | beta read from the wrong column | killed | test_property_every_constraint_is_honoured |
| F02 | sector ETFs have no sector | killed | test_property_every_constraint_is_honoured |
| F03 | no sector cap | killed | test_property_every_constraint_is_honoured |
| F04 | no style cap | killed | test_property_every_constraint_is_honoured |
| F05 | no turnover cap | killed | test_property_every_constraint_is_honoured |
| F06 | the ADV cap ignores the NAV | killed | test_property_every_constraint_is_honoured |
| F07 | unknown shortability may grow a short | killed | test_property_every_constraint_is_honoured |
| F08 | an unshortable name may be shorted | killed | test_property_every_constraint_is_honoured |
| F09 | an unusable ADV may grow | killed | test_property_every_constraint_is_honoured |
| F10 | no net floor | killed | test_property_every_constraint_is_honoured |
| F11 | the turnover offset is forgotten | killed | test_property_every_constraint_is_honoured |
| F12 | no netting box | killed | test_property_every_constraint_is_honoured |
| F13 | no dust drop at level 2 | killed | test_property_every_constraint_is_honoured |
| F14 | the fund is not held to the vol target | killed | test_property_every_constraint_is_honoured |
| F15 | a pod's budget is not a variance share | killed | test_property_every_constraint_is_honoured |
| F16 | weight pods are scaled up to their caps | killed | test_property_every_constraint_is_honoured |
| F17 | a standing request is not clipped to the mandate | killed | test_property_every_constraint_is_honoured |
| F18 | shrink-only is ignored for weight pods | killed | test_property_every_constraint_is_honoured |
| F19 | a held pod may grow | killed | test_property_every_constraint_is_honoured |
| F20 | max_weight ignored in a view pod | killed | test_property_every_constraint_is_honoured |
| F21 | a long-only mandate ignored | killed | test_property_every_constraint_is_honoured |
| F22 | pod targets are the pod books | killed | test_property_every_constraint_is_honoured |
| F23 | report gross is the net | killed | test_property_every_constraint_is_honoured |
| F24 | report turnover ignores closed names | killed | test_property_every_constraint_is_honoured |
| F25 | report beta unweighted | killed | test_property_every_constraint_is_honoured |
| F26 | a kept day returns the pod sum | killed | test_property_every_constraint_is_honoured |
| F27 | nothing is ever relaxed | killed | test_property_every_constraint_is_honoured |
| F28 | the relaxed values are not reported | killed | test_property_every_constraint_is_honoured |
| F29 | the pod sum is always re-solved | killed | test_property_every_constraint_is_honoured |
| F30 | level 2 adds to the pod sum (double) | killed | test_property_every_constraint_is_honoured |
| F31 | a view pod does not use its views | killed | test_property_every_constraint_is_honoured |
| F32 | the next day differs: standing books are cut | killed | test_property_every_constraint_is_honoured |
```
