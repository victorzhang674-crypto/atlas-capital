#!/bin/zsh
# Phase 4 checkpoint, after Tier 2: the merged-result checks on the commit `main` is fast-forwarded
# to (43e293d), in this worktree with a clean tree. Keys unset.
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f
export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
unset DEEPSEEK_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY ATLAS__DATA__LAKE_PATH
P=Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-tier2-merged
hdr() { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $1"; }
run() { local out=$P-$1.txt; shift; hdr "$*" > $out; eval "$*" >> $out 2>&1; local rc=$?; echo "EXIT $rc" >> $out; echo "$out done rc=$rc $(date)"; }
run pytest "uv run pytest -q"
run make-check "make check"
echo "ALL DONE $(date)"
