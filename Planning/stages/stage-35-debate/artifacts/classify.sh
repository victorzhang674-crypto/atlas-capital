#!/bin/bash
# Stage 35: re-run each listed mutant's tests in a plain process (no fork): mutmut 3.8.1's forked
# workers die ("suspicious") on this Mac in tests that run real agents / chromadb memory.
# usage: W=<worktree> bash classify.sh LISTFILE OUTFILE  -> "<mutant> <pytest exit code> <summary>"
# (1 = killed, 0 = survived, other = error). The copy is $COPY (default $TMPDIR/s35/mutcopy, a copy
# of the commit in mutated-commit.txt with mutmut-setup.cfg as setup.cfg, after `mutmut run`);
# mutmut is installed offline in $TMPDIR/s34/mutlib (Stage 34). EXTRA adds pytest arguments.
W=${W:?set W to the worktree root}
cd "${COPY:-$TMPDIR/s35/mutcopy}/mutants"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/src:$TMPDIR/s34/mutlib W EXTRA
: > "$2"
one() {
  out=$(MUTANT_UNDER_TEST=$1 "$W/.venv/bin/python" -m pytest -q -p no:cacheprovider -x \
    tests/unit/agents/debate tests/unit/orchestration/test_team.py \
    tests/unit/orchestration/test_orchestration_debate.py \
    tests/unit/orchestration/test_graph_recorded.py $EXTRA 2>&1)
  rc=$?
  echo "$1 $rc $(echo "$out" | grep -E 'passed|failed|error' | tail -1)"
}
export -f one
xargs -P 4 -n 1 bash -c 'one "$0"' < "$1" >> "$2"
echo done
