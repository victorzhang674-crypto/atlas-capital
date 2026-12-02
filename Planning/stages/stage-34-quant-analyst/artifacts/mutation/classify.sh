#!/bin/bash
# Stage 34: re-run each mutant's tests in a plain process (no fork): mutmut 3.8.1's forked
# workers end with SIGTRAP ("suspicious") on this Mac whenever the tests pass.
# usage: W=<worktree> bash classify.sh LISTFILE OUTFILE  -> "<mutant> <pytest exit code> <summary>"
# (1 = killed, 0 = survived). The copy is $COPY (default $TMPDIR/s34/mutcopy; part 7: $TMPDIR/s34/mut2;
# setup: mutmut-setup.cfg);
# mutmut is installed offline in $TMPDIR/s34/mutlib. EXTRA adds pytest arguments.
W=${W:?set W to the worktree root}
cd "${COPY:-$TMPDIR/s34/mutcopy}/mutants"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/src:$TMPDIR/s34/mutlib W EXTRA
: > "$2"
one() {
  out=$(MUTANT_UNDER_TEST=$1 "$W/.venv/bin/python" -m pytest -q -p no:cacheprovider -x \
    tests/unit/agents/research/test_quant_tools.py tests/unit/agents/research/test_quant.py \
    tests/unit/agents/research/test_quant_inputs.py tests/unit/agents/research/test_quant_tools_pit.py \
    tests/unit/agents/research/test_quant_config.py $EXTRA 2>&1)
  rc=$?
  echo "$1 $rc $(echo "$out" | grep -E 'passed|failed|error' | tail -1)"
}
export -f one
xargs -P 4 -n 1 bash -c 'one "$0"' < "$1" >> "$2"
echo done
