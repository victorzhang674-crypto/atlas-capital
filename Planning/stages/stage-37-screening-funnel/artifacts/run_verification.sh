#!/bin/zsh
# Stage 37 Task 12: the verification commands, one after another, each to its own file in
# this folder with an `exit N` line of its own. Usage: run_verification.sh [suffix]
# (suffix names a re-run, e.g. "-r2"). Run from the worktree root.
set -u
out=Planning/stages/stage-37-screening-funnel/artifacts
sfx=${1:-}
export UV_CACHE_DIR=${UV_CACHE_DIR:-$TMPDIR/uv-cache} UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4

run() {  # run <file> <command...>
  local name=$1 f=$out/$1; shift
  { echo "\$ $*"; echo "started $(date -u +%FT%TZ)"; } > $f
  "$@" >> $f 2>&1
  local rc=$?
  { echo; echo "finished $(date -u +%FT%TZ)"; echo "exit $rc"; } >> $f
  echo "$name exit $rc"
}

echo "commit $(git rev-parse HEAD)"
run brief-verify$sfx.txt uv run pytest tests/unit/portfolio/test_screening.py -q
run pytest$sfx.txt uv run pytest -q
run make-check$sfx.txt make check
run make-test-integration$sfx.txt make test-integration
run coverage$sfx.txt uv run pytest tests/unit/portfolio tests/unit/data/news tests/unit/agents/thesis/test_thesis_registry.py --cov=src/atlas/portfolio --cov=src/atlas/data/news --cov-report=term-missing -q
echo all-done
