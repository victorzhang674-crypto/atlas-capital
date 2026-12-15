#!/bin/bash
# Stage 40 (copied from Stages 38-39): re-run each listed mutant's tests in a plain process (no fork), against the tests
# copied into the mutant copy. usage: W=<worktree> bash classify.sh LISTFILE OUTFILE
# -> "<mutant> <pytest exit code> <summary>" (1 = killed, 0 = survived, other = error).
W=${W:?set W to the worktree root}
cd "${COPY:-$TMPDIR/s40/mutcopy}/mutants"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 POLARS_MAX_THREADS=1 RAYON_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/src:${MUTLIB:-$TMPDIR/s38/mutlib} W
export TESTS=${TESTS:-"tests/unit/agents/pods tests/unit/orchestration/test_light_research.py"}
: > "$2"
one() {
  out=$(MUTANT_UNDER_TEST=$1 "$W/.venv/bin/python" -m pytest -q -p no:cacheprovider -p no:randomly -x $TESTS 2>&1)
  rc=$?
  echo "$1 $rc $(echo "$out" | grep -E 'passed|failed|error' | tail -1)"
}
export -f one
xargs -P 4 -n 1 bash -c 'one "$0"' < "$1" >> "$2"
echo done
