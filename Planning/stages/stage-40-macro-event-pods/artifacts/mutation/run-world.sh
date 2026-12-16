#!/bin/bash
# Stage 40 Task 10, part 11 (after A10): mutmut 3.8.1 on `EventDrivenPod._world` only, the one function A10
# changed after run 2; adapted from run.sh (as Stage 39's run-sector-quotas.sh). Copy = `git archive HEAD` of the
# final tree plus the final test files; run2/mutmut-setup.cfg as setup.cfg. mutmut from $MUTLIB (--no-deps), run with
# the worktree's venv Python. usage: W=<worktree> COPY=<copy> bash run-world.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:-$TMPDIR/s38/mutlib}
cd "${COPY:?set COPY to the scratch copy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
mm() { "$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' "$@"; }
mm run --max-children 4 "atlas.agents.pods.event_driven.xǁEventDrivenPodǁ_world__mutmut_*" > "$1" 2>&1
echo "exit $?" >> "$1"
mm results --all true > "$1.results" 2>&1
echo done
