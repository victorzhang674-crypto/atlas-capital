#!/bin/bash
# Stage 38 Task 10: mutmut 3.8.1 on `src/atlas/agents/pods/` (every module), run on a copy of the
# final source (hashes in mutated-files.sha256) with mutmut-setup.cfg as setup.cfg. mutmut comes
# from $MUTLIB (installed --no-deps with setproctitle, junit-xml, toml, libcst) and runs with the
# worktree's venv Python. usage: W=<worktree> bash run.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:-$TMPDIR/s38/mutlib}
cd "${COPY:-$TMPDIR/s38/mutcopy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
"$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' run --max-children 4 > "$1" 2>&1
echo "exit $?" >> "$1"
"$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' results --all true > "$1.results" 2>&1
echo done
