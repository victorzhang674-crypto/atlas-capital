#!/bin/bash
# Stage 41 Task 9: mutmut 3.8.1 on `atlas.portfolio.views` and `atlas.portfolio.black_litterman`, on a git-archive
# copy of the final source (hashes in mutated-files.sha256) with mutmut-setup.cfg as setup.cfg. Adapted from Stage 40.
# usage: W=<worktree> COPY=<copy> MUTLIB=<mutmut dir> bash run.sh OUTFILE
W=${W:?set W to the worktree root}
MUTLIB=${MUTLIB:?set MUTLIB}
cd "${COPY:?set COPY to the scratch copy}"
export LOKY_MAX_CPU_COUNT=1 PYTHONPATH=$PWD/mutants/src:$MUTLIB
mm() { "$W/.venv/bin/python" -c 'import sys; from mutmut.__main__ import cli; sys.argv[0] = "mutmut"; cli()' "$@"; }
mm run --max-children 4 > "$1" 2>&1
echo "exit $?" >> "$1"
mm results --all true > "$1.results" 2>&1
echo done
