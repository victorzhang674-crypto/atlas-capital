#!/bin/zsh
# Phase 4 checkpoint (Stages 29-36), 2026-12-10, after Tier 3 (A12 reservation bounds; A4/A5
# grounding binding; AAPL/JPM/XOM re-recorded; partial live sample): the full suite, make check,
# the Verify commands of Stages 24, 26 and 29-36, the three replay CLIs, integration, and the
# secrets scan. Keys unset: everything must run offline.
cd /Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f
export UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4
unset DEEPSEEK_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY ATLAS__DATA__LAKE_PATH
A=Planning/stages/stage-36-research-director/artifacts
P=$A/phase4-checkpoint-tier3
hdr() { echo "HEAD $(git rev-parse HEAD) dirty-files $(git status --short | wc -l | tr -d ' ') $(date)"; echo "\$ $1"; }
run() { # run <out-suffix> <command>
  local out=$P-$1.txt; shift
  hdr "$*" > $out
  eval "$*" >> $out 2>&1; local rc=$?
  echo "EXIT $rc" >> $out; echo "$out done rc=$rc $(date)"
}
run pytest "uv run pytest -q"
run make-check "make check"
run verify-24 "uv run pytest tests/unit/llm -q"
for f in fundamental technical news sentiment macro quant; do
  run verify-$f "uv run pytest tests/unit/agents/research/test_$f.py -q"
done
run verify-checks "uv run pytest tests/unit/agents/research/test_research_checks.py tests/unit/agents/research/test_research_checks_binding.py -q"
run verify-debate "uv run pytest tests/unit/agents/debate -q"
run verify-26-36 "uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay"
for s in JPM XOM; do
  run replay-cli-$s "ATLAS__DATA__LAKE_PATH=$TMPDIR/p4/no-lake uv run atlas research $s --date 2024-05-01 --replay"
done
run integration "make test-integration"
run secrets-scan "uv run python $A/phase4-checkpoint-tier3-secrets-scan.py"
echo "ALL DONE $(date)"
