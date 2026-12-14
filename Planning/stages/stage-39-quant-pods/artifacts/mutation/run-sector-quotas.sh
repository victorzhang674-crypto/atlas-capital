#!/bin/bash
# Stage 39 Task 10, part 7 (after A9): mutmut 3.8.1 on `sector_quotas` only; adapted from run.sh. Was: the two Stage 39 modules (`atlas.agents.pods.systematic`,
# `atlas.agents.pods.statarb`), on a copy of the final source (hashes in mutated-files.sha256)
# with mutmut-setup.cfg as setup.cfg (source `src/atlas/agents/pods/`, tests
# `tests/unit/agents/pods`). mutmut comes from $MUTLIB (installed --no-deps, as Stage 38) and
# runs with the worktree's venv Python. usage: W=<worktree> COPY=<copy> bash run.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:-$TMPDIR/s38/mutlib}
cd "${COPY:?set COPY to the scratch copy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
mm() { "$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' "$@"; }
mm run --max-children 4 "atlas.agents.pods.systematic.x_sector_quotas*" > "$1" 2>&1
echo "exit $?" >> "$1"
mm results --all true > "$1.results" 2>&1
echo done
