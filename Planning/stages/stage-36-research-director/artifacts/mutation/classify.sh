#!/bin/bash
# Stage 36: re-run each listed mutant's tests in a plain process (no fork): mutmut 3.8.1's forked
# workers die ("suspicious") on this Mac. usage: W=<worktree> bash classify.sh LISTFILE OUTFILE
# -> "<mutant> <pytest exit code> <summary>" (1 = killed, 0 = survived, other = error). The copy is
# $COPY (default $TMPDIR/s36/mutcopy: the commit in mutated-commit.txt, mutmut-setup.cfg as
# setup.cfg, after `mutmut run`); mutmut + libcst installed --no-deps in $TMPDIR/s36/mutlib.
# EXTRA adds pytest arguments; TESTS overrides the test selection.
W=${W:?set W to the worktree root}
cd "${COPY:-$TMPDIR/s36/mutcopy}/mutants"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 POLARS_MAX_THREADS=1 RAYON_NUM_THREADS=1 LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/src:$TMPDIR/s36/mutlib W EXTRA
export TESTS=${TESTS:-"tests/unit/agents/thesis tests/unit/orchestration/test_team_director.py tests/unit/cli/test_research_thesis_cmd.py"}
: > "$2"
one() {
  out=$(MUTANT_UNDER_TEST=$1 "$W/.venv/bin/python" -m pytest -q -p no:cacheprovider -x $TESTS $EXTRA 2>&1)
  rc=$?
  echo "$1 $rc $(echo "$out" | grep -E 'passed|failed|error' | tail -1)"
}
export -f one
xargs -P 4 -n 1 bash -c 'one "$0"' < "$1" >> "$2"
echo done
