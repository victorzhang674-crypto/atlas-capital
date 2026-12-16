#!/bin/zsh
# Stage 40 Task 10 (copied from Stage 39): the verification runs, one after another, each to its own file with its
# exit code on a line of its own. Usage: task10-checks.sh <artifacts dir> (run from the worktree).
out=$1
export UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
step() {  # name, command...
  local name=$1; shift
  local start=$(date +%s)
  "$@" > "$out/$name.txt" 2>&1
  local rc=$?
  printf '\nexit %s\nseconds %s\n' "$rc" "$(( $(date +%s) - start ))" >> "$out/$name.txt"
  echo "$name exit $rc"
}
step verify-pods uv run pytest tests/unit/agents/pods -q
step pytest uv run pytest -q
step make-check make check
step make-test-integration make test-integration
step coverage uv run pytest tests/unit/agents/pods tests/unit/orchestration/test_light_research.py tests/unit/orchestration/test_light_research_edges.py -q --cov=src/atlas/agents/pods --cov=src/atlas/orchestration --cov-report=term-missing --cov-branch
echo done
