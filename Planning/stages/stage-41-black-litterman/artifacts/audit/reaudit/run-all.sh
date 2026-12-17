#!/bin/zsh
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/upbeat-dewdney-7c8ed8
export UV_CACHE_DIR=$TMPDIR/uv-cache-s41 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit
A=Planning/stages/stage-41-black-litterman/artifacts/audit/reaudit
(date; git rev-parse HEAD; uv run pytest tests/unit/portfolio/test_black_litterman.py -q) > $A/verify.txt 2>&1; echo "exit=$?" >> $A/verify.txt
(date; uv run pytest -q) > $A/pytest.txt 2>&1; echo "exit=$?" >> $A/pytest.txt; date >> $A/pytest.txt
(date; make check) > $A/make-check.txt 2>&1; echo "exit=$?" >> $A/make-check.txt; date >> $A/make-check.txt
(date; make test-integration) > $A/make-test-integration.txt 2>&1; echo "exit=$?" >> $A/make-test-integration.txt; date >> $A/make-test-integration.txt
echo done > $A/.chain-done
