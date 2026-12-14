#!/bin/bash
# Part 7 last round: each listed mutant against the part-7 tests (copies in the mutant copy).
# usage: bash eq_round.sh LIST OUT
W=/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/eloquent-nash-85e90f
cd /tmp/claude-501/s39/mutcopy/mutants
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/src:/tmp/claude-501/s38/mutlib W
one() {
  out=$(MUTANT_UNDER_TEST=$1 "$W/.venv/bin/python" -m pytest -q -p no:cacheprovider -p no:randomly tests/unit/agents/pods/test_p7_systematic_cal.py tests/unit/agents/pods/test_p7_statarb_cal.py -k "run_s_calendar or formation_rows_before or never_formed or other_scoring_settings or exactly_formation_rows" 2>&1)
  echo "$1 $? $(echo "$out" | grep -E 'passed|failed|error' | tail -1)"
}
export -f one
: > "$2"
xargs -P 4 -n 1 bash -c 'one "$0"' < "$1" >> "$2"
echo done
