#!/bin/zsh
# Stage 36 Task 16: the checks on the result of merging main into the stage branch (Rule 6A.3).
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/sad-wright-6184de
export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
unset DEEPSEEK_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY
A=Planning/stages/stage-36-research-director/artifacts
run() { out=$1; shift; { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $*"; eval "$@" 2>&1; echo "EXIT $?"; } > $A/$out; echo "$out done $(date)"; }
run merged-verify-brief.txt "uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay"
run merged-pytest.txt "uv run pytest -q"
run merged-make-check.txt "make check"
run merged-make-test-integration.txt "make test-integration"
