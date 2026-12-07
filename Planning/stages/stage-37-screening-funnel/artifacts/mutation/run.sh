#!/bin/bash
# Stage 37 Task 12: mutmut 3.8.1 on `src/atlas/portfolio/screening.py`, run on a copy of the commit
# in mutated-commit.txt (git archive) with mutmut-setup.cfg as setup.cfg. mutmut is taken from
# $MUTLIB (installed --no-deps; default the Stage 36 one), run with the worktree's venv Python.
# usage: W=<worktree> bash run.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:-$TMPDIR/s36/mutlib}
cd "${COPY:-$TMPDIR/s37/mutcopy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
"$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' run --max-children 4 > "$1" 2>&1
echo "exit $?" >> "$1"
"$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' results --all true > "$1.results" 2>&1
echo done
