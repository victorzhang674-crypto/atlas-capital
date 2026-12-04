#!/bin/zsh
# Stage 35 Task 13 final run (part 5): brief Verify, coverage, serial suite, make check, integration.
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-35-planning-audit-f2f629
export UV_CACHE_DIR=$TMPDIR/uv-cache-s35 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
A=Planning/stages/stage-35-debate/artifacts
hdr() { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $1"; }
hdr "uv run pytest tests/unit/agents/debate -q" > $A/verify-brief.txt
uv run pytest tests/unit/agents/debate -q >> $A/verify-brief.txt 2>&1; echo "EXIT $?" >> $A/verify-brief.txt; echo "brief done $(date)"
hdr "uv run pytest tests/unit/agents/debate tests/unit/orchestration -q --cov=atlas.agents.debate --cov=atlas.orchestration.team --cov-report=term-missing" > $A/coverage.txt
uv run pytest tests/unit/agents/debate tests/unit/orchestration -q --cov=atlas.agents.debate --cov=atlas.orchestration.team --cov-report=term-missing >> $A/coverage.txt 2>&1; echo "EXIT $?" >> $A/coverage.txt; echo "coverage done $(date)"
hdr "uv run pytest -q" > $A/pytest.txt
uv run pytest -q >> $A/pytest.txt 2>&1; echo "EXIT $?" >> $A/pytest.txt; echo "pytest done $(date)"
hdr "make check" > $A/make-check.txt
make check >> $A/make-check.txt 2>&1; echo "EXIT $?" >> $A/make-check.txt; echo "make check done $(date)"
hdr "make test-integration" > $A/make-test-integration.txt
make test-integration >> $A/make-test-integration.txt 2>&1; echo "EXIT $?" >> $A/make-test-integration.txt; echo "integration done $(date)"
