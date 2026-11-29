#!/bin/zsh
# Stage 32 final verification (part 4): each command alone, its raw output and exit code in
# this folder. Run from the worktree root with UV_CACHE_DIR / UV_NO_SYNC / LOKY_MAX_CPU_COUNT set.
A=Planning/stages/stage-32-sentiment-analyst/artifacts
run() { out=$1; shift; print "\$ $*" > $A/$out; "$@" >> $A/$out 2>&1; rc=$?; print "\nexit $rc" >> $A/$out; print "$out exit $rc"; }
run verify-brief.txt uv run pytest tests/unit/agents/research/test_sentiment.py -q
run pytest-full.txt uv run pytest -q
run make-check.txt make check
run test-integration.txt make test-integration
print "done"
