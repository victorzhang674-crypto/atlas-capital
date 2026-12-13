#!/bin/bash
# Stage 38 Task 10: round 1 = the "suspicious" mutants against the tests mutmut ran (plain
# processes); round 2 = the survivors against the tests written from them (the worktree's pod
# tests, copied into the mutant copy first). usage: W=<worktree> bash rounds.sh
W=${W:?set W to the worktree root}
M=$W/Planning/stages/stage-38-pod-framework/artifacts/mutation
C=${COPY:-$TMPDIR/s38/mutcopy}
bash "$M/classify.sh" "$M/round1-suspicious-list.txt" "$M/classify-1.txt"
cp "$W"/tests/unit/agents/pods/*.py "$C/mutants/tests/unit/agents/pods/"
diff -rq -x __pycache__ "$W/tests/unit/agents/pods" "$C/mutants/tests/unit/agents/pods" && echo "tests copied"
bash "$M/classify.sh" "$M/round2-list.txt" "$M/classify-2.txt"
