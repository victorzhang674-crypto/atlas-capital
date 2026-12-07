#!/bin/zsh
# Phase 4 checkpoint (Stages 29-36), 2026-12-07, after Tier 1 (the macro outlook cache bound to
# its lake, DataView.lake_id): gate, make check, the changed modules' tests, Stage 36's Verify,
# integration. Keys unset: everything must run offline.
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f
export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
unset DEEPSEEK_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY
P=Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07
hdr() { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $1"; }
run() { # run <out-suffix> <command>
  local out=$P-$1.txt; shift
  hdr "$*" > $out
  eval "$*" >> $out 2>&1; local rc=$?
  echo "EXIT $rc" >> $out; echo "$out done rc=$rc $(date)"
}
run tier1-pytest "uv run pytest -q"
run tier1-make-check "make check"
run tier1-verify-changed "uv run pytest tests/unit/agents/research/test_macro.py tests/unit/data/test_view_pit.py tests/unit/data/test_view_threads.py tests/unit/orchestration/test_team.py -q"
run tier1-verify-36 "uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay"
run tier1-integration "make test-integration"
echo "ALL DONE $(date)"
