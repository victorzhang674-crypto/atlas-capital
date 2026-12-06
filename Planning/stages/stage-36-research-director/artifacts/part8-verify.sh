#!/bin/zsh
# Stage 36 part 8 final run (JPM and XOM bundles, after the database-thread fix): brief Verify, coverage, serial suite, make check, integration, secrets.
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/sad-wright-6184de
export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
unset DEEPSEEK_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY
A=Planning/stages/stage-36-research-director/artifacts
hdr() { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $1"; }
hdr "uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay" > $A/part8-verify-brief.txt
{ uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay; } >> $A/part8-verify-brief.txt 2>&1; echo "EXIT $?" >> $A/part8-verify-brief.txt; echo "brief done $(date)"
C="uv run pytest tests/unit/agents/thesis tests/unit/orchestration tests/unit/cli/test_research_thesis_cmd.py -q -n 4 --cov=src/atlas/agents --cov=src/atlas/orchestration --cov-report=term-missing"
hdr "$C" > $A/part8-coverage.txt
eval $C >> $A/part8-coverage.txt 2>&1; echo "EXIT $?" >> $A/part8-coverage.txt; echo "coverage done $(date)"
hdr "uv run pytest -q" > $A/part8-pytest.txt
uv run pytest -q >> $A/part8-pytest.txt 2>&1; echo "EXIT $?" >> $A/part8-pytest.txt; echo "pytest done $(date)"
hdr "make check" > $A/part8-make-check.txt
make check >> $A/part8-make-check.txt 2>&1; echo "EXIT $?" >> $A/part8-make-check.txt; echo "make check done $(date)"
hdr "make test-integration" > $A/part8-make-test-integration.txt
make test-integration >> $A/part8-make-test-integration.txt 2>&1; echo "EXIT $?" >> $A/part8-make-test-integration.txt; echo "integration done $(date)"
uv run python $A/secrets_scan.py $A/part8-secrets-scan.txt; echo "secrets done $?"
