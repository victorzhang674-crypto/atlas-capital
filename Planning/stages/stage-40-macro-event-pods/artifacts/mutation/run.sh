#!/bin/bash
# Stage 40 Task 10: mutmut 3.8.1 on the three Stage 40 modules (`atlas.agents.pods.global_macro`,
# `atlas.agents.pods.event_driven`, `atlas.orchestration.light_research`), on a copy of the final
# source (hashes in mutated-files.sha256) with mutmut-setup.cfg as setup.cfg. mutmut comes from
# $MUTLIB (installed --no-deps, as Stages 38-39) and runs with the worktree's venv Python.
# usage: W=<worktree> COPY=<copy> bash run.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:-$TMPDIR/s38/mutlib}
cd "${COPY:?set COPY to the scratch copy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
mm() { "$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' "$@"; }
mm run --max-children 4 "atlas.agents.pods.global_macro*" "atlas.agents.pods.event_driven*" "atlas.orchestration.light_research*" > "$1" 2>&1
echo "exit $?" >> "$1"
mm results --all true > "$1.results" 2>&1
echo done
