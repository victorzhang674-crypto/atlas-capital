#!/bin/bash
# Stage 40 part 7: plain-process re-runs (classify.sh) of one list of mutants per module, each module's mutants
# against its own test files plus the registry tests (a full pods-folder run per mutant takes ~10 min serial).
# usage: W=<worktree> COPY=<copy> bash classify-by-module.sh <prefix> <outdir>
#   reads <prefix>-global_macro.txt, <prefix>-event_driven.txt, <prefix>-light_research.txt;
#   writes <outdir>/classify-<prefix-basename>-<module>.txt ("<mutant> <exit> <summary>"; 1 killed, 0 survived).
P=tests/unit/agents/pods
here=$(cd "$(dirname "$0")" && pwd)
for m in global_macro event_driven light_research; do
  case $m in
    global_macro) t="$P/test_global_macro_rules.py $P/test_global_macro_pm.py $P/test_global_macro_pod.py $P/test_pod_registry.py $EXTRA_GM" ;;
    event_driven) t="$P/test_event_rules.py $P/test_event_pm.py $P/test_event_pod.py $P/test_pod_registry.py $EXTRA_ED" ;;
    light_research) t="tests/unit/orchestration/test_light_research.py $P/test_pod_registry.py $EXTRA_LR" ;;
  esac
  f="$1-$m.txt"
  [ -s "$f" ] || continue
  TESTS="$t" bash "$here/classify.sh" "$f" "$2/classify-$(basename "$1")-$m.txt"
done
echo all done
