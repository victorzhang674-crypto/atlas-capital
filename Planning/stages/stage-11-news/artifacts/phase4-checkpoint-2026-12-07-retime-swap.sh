#!/bin/zsh
# Phase 4 checkpoint 2026-12-07, Tier 2 item 2 (Codex A1): put the news and news_sentiment tables
# re-timed on a scratch copy (phase4-checkpoint-2026-12-07-retime-scratch.py/.txt) into the main
# lake. The scratch copy must have been made from the current main tables: the script checks the
# backup digests against the ones recorded before the re-time. The old tables are kept in a dated
# backup under <lake>/cache/ (copied and checked first; nothing is deleted before), then each table
# directory is replaced by the re-timed one and compared file by file (SHA-256).
#   zsh <this script> <main lake> <scratch lake> <output file>
set -u
LAKE=$1; SCRATCH=$2; OUT=$3
TABLES=(news news_sentiment)
typeset -A BEFORE
BEFORE=(news 8e0de32a22dafa92 news_sentiment 090417525c76fc00)
BACKUP=$LAKE/cache/backup-phase4-news-retime-2026-12-07
digest() { (cd $1 && find . -type f -print0 | sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -c1-16) }
{
  echo "=== swap into $LAKE from $SCRATCH, $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [ -e $BACKUP ]; then echo "STOP: $BACKUP exists already"; echo "swap exit 1"; exit 1; fi
  for t in $TABLES; do
    d=$(digest $LAKE/curated/$t)
    [ "$d" = "${BEFORE[$t]}" ] || { echo "STOP: $t changed since the scratch copy ($d, expected ${BEFORE[$t]})"; echo "swap exit 1"; exit 1; }
  done
  mkdir -p $BACKUP || { echo "swap exit 1"; exit 1; }
  for t in $TABLES; do
    cp -Rp $LAKE/curated/$t $BACKUP/$t || { echo "backup of $t failed"; echo "swap exit 1"; exit 1; }
    [ "$(digest $LAKE/curated/$t)" = "$(digest $BACKUP/$t)" ] || { echo "backup of $t differs"; echo "swap exit 1"; exit 1; }
    echo "backed up $t: $(du -sh $BACKUP/$t | cut -f1) digest $(digest $BACKUP/$t)"
  done
  cp -p $LAKE/curated/_meta.json $BACKUP/_meta.json
  for t in $TABLES; do
    rm -rf $LAKE/curated/$t.new && cp -Rp $SCRATCH/curated/$t $LAKE/curated/$t.new || { echo "copy of $t failed"; echo "swap exit 1"; exit 1; }
    [ "$(digest $LAKE/curated/$t.new)" = "$(digest $SCRATCH/curated/$t)" ] || { echo "copy of $t differs"; echo "swap exit 1"; exit 1; }
  done
  for t in $TABLES; do
    mv $LAKE/curated/$t $LAKE/curated/$t.old && mv $LAKE/curated/$t.new $LAKE/curated/$t && rm -rf $LAKE/curated/$t.old
    echo "replaced $t: digest now $(digest $LAKE/curated/$t) (scratch $(digest $SCRATCH/curated/$t))"
  done
  cmp -s $LAKE/curated/_meta.json $SCRATCH/curated/_meta.json && echo "_meta.json: identical to the scratch copy's" || echo "_meta.json: DIFFERS from the scratch copy's"
  echo "swap exit 0"
} > $OUT 2>&1
