#!/bin/bash
# Stage 36 Task 14: mutmut 3.8.1 (uv --with, needs pypi.org + files.pythonhosted.org) on a copy of the
# commit in mutated-commit.txt with mutmut-setup.cfg as setup.cfg. usage: W=<worktree> bash run.sh OUTFILE
W=${W:?}
cd "${COPY:-$TMPDIR/s36/mutcopy}"
export LOKY_MAX_CPU_COUNT=1 UV_CACHE_DIR=$TMPDIR/uv-cache-s36 PYTHONPATH=$PWD/mutants/src
uv run --project "$W" --with mutmut==3.8.1 mutmut run --max-children 4 > "$1" 2>&1
echo "exit $?" >> "$1"
uv run --project "$W" --with mutmut==3.8.1 mutmut results > "$1.results" 2>&1
echo done
