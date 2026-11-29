# Hand-off 4 — Stage 32 Sentiment analyst agent — 2026-11-29

- **Original request (owner's words):** "Please plan, execute and audit stage 32." Then, after part 3 stopped: "please re-audit the entire stage."
- **Stage / status:** 32 — Sentiment analyst agent — IN PROGRESS (parts 1–4 committed; part 5 continues)
- **Branch / worktree / last commit:** `claude/stage-32-planning-audit-02f852` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-32-planning-audit-02f852` · the `stage-32 (part 4): …` commit that adds this file (check `git log -1`; part 3 `72130b2`, CI success run 46259530665). `main` = `origin/main` = `97e3c69` at the time of writing.
- **Why the hand-off:** the context guard reported 60% (323,032 tokens) right after mutation run 1.

## Done so far (with evidence; details in `worklog.md` part 4)
- Rule 7.6 checks of part 3: all as recorded; CI on `72130b2` success.
- **The re-audit itself is done**, written in `artifacts/audit-report.md` (rewritten; read it). Defects fixed test-first: **R1** percentile written across its extreme bound (`fmt_percentile`, `percentile_bounds`, `SentimentReading.shown`), **R2** the band in messages cut to [-1, 1] and `anchor_band` ≥ 0.01. Added: R3 row-order test for `Sentiment.detail`, R4 dead `_ago` branch removed, R5 three tests for untested paths, an edit point-in-time test, R6 real-lake `max_articles` check (no change). A3 decided: Backlog (a new grounding message would re-record Stage 30's fixture too). The recorded fixture's request is unchanged (replay passes).
- Coverage: `research/sentiment.py`, `tools/sentiment_tools.py`, `data/sentiment/aggregate.py` all 100% (`artifacts/coverage.txt`).
- Mutation run 1 (`artifacts/mutation/mutation-summary.md`): 1,456 mutants, 1,322 killed by mutmut, 134 not; plain re-run → 9 more killed, **125 survivors** listed in `artifacts/mutation/survivors-after-classify.txt`.
- PROGRESS.md: Decisions log row (2026-11-29, stage 32) and five Backlog items written; M4 line updated. Not yet: status, checkbox, handoff note, evidence block.
- Safe boundary: ruff, format (559 files), mypy (196 files) clean; 2336 passed in the changed areas (`artifacts/part4-boundary-tests.txt`).

## Current position
plan.md Task 10, mutation testing: run 1 done and classified by exit code; the 125 survivors not yet read.

## Next steps, in order
1. Rule 7.6 checks: `git status` clean, `git log -1` = the part 4 commit; `uv run pytest tests/unit/agents/research -q -n 4` green; CI on the pushed part 4 commit by full SHA.
2. The 125 survivors: the scratch copy `$TMPDIR/s32/mutcopy` (with `mutants/`) and `$TMPDIR/s31/mutlib` should still exist; if the copy is gone, rebuild it (rsync the worktree excluding `/.venv /data /.git /mutants /.context-guard /Planning __pycache__`, copy `artifacts/mutation/mutmut-setup.cfg` to `setup.cfg`, run mutmut again: ~66 min). Get each diff with `from mutmut.mutation.diff_apply import get_diff_for_mutant` run inside the copy (`PYTHONPATH=$TMPDIR/s31/mutlib`) and save them to `artifacts/mutation/survivor-diffs-1.txt`. Classify each (equivalent, or a real gap). Expect real gaps among: `_count` (singular "1 article" untested), `baseline` (the logged warning / `None` paths), `social_posts` texts, `prefetch` (normalisation, gap names), `check_output` / `finalize` message texts and branches, `_divergence_texts`. Many `aggregate.py` ones (Stage 12's `_scored`, `_as_of`, `daily`) may be equivalent or Stage 12 gaps: in-scope only where Stage 32 changed the code (`decay_weights`, `decayed_sentiment`, `_chosen`, `_aggregate`, `detail`); record the rest as Stage 12 gaps in the summary, not fixed.
3. Kill the real ones test-first (tests only, unless a mutant shows a code defect); re-run the survivors with `classify.sh` (sync new tests into `$TMPDIR/s32/mutcopy/mutants/tests` first; `--deselect` nothing new); write `artifacts/mutation/final-survivors-classified.tsv` and finish `mutation-summary.md` (killed count / total, %); add the result to `audit-report.md` "Coverage and mutation".
4. Final runs, nothing else running: `zsh Planning/stages/stage-32-sentiment-analyst/artifacts/verify.sh` (brief Verify, `uv run pytest -q`, `make check`, `make test-integration`; each to its own file in `artifacts/`, ~25 min; run it in the background).
5. Records: `verification.md` (from the template already there; ALL CRITERIA VERIFIED only if true), PROGRESS.md (status `DONE`, checkbox, "Current stage" → 33, "Stages done" 32 / 66, "Last updated", the Stage 32 handoff note and its Verification evidence block, as Stage 31's), plan.md Task 10 boxes, worklog.
6. Git (Rule 6A): review the staged diff; commit `stage-32: Sentiment analyst agent`; `git fetch`, merge `origin/main` if it moved; re-run `uv run pytest -q` + `make check` on the merged result; push the branch (`allowed_domains: github.com`); CI by full SHA (`curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>`, `allowed_domains: api.github.com`); fast-forward `main` in the owner's Terminal panel (main checkout not writable from the sandbox), run the merged-main checks there, push `main`; CI on `main`; record hashes and CI in worklog / verification / PROGRESS (a records commit, then push and CI again).

## Open problems / suspicions
- None failing. The live test can end `low_quality` (A3); anchoring holds either way.

## Decisions taken and still owed
- Taken: D1–D9; part 2 refinements; A1, A2 (part 3); R1, R2 fixes, `anchor_band` lower bound 0.01, A3 to the Backlog (part 4). Owed to the owner: nothing.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run …`; `LOKY_MAX_CPU_COUNT=4`; commits also need `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- mutmut: `cd $TMPDIR/s32/mutcopy && PYTHONPATH=$TMPDIR/s32/mutcopy/mutants/src:$TMPDIR/s31/mutlib LOKY_MAX_CPU_COUNT=1 <worktree>/.venv/bin/python -m mutmut run --max-children 4`; `mutmut results --all true` with `PYTHONPATH=$TMPDIR/s31/mutlib`; classify with `W=<worktree> artifacts/mutation/classify.sh LIST OUT` (each mutant ~60 s, 4 in parallel).
- Never run the full suite or `make check` while mutmut runs (CPU, timing tests). Never `cd` into a package or test folder in Bash. Main lake read-only `~/Projects/atlas-capital/data`. More: memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md`, `worklog.md` (part 4), `artifacts/audit-report.md`, `artifacts/mutation/mutation-summary.md`, then `src/atlas/agents/tools/sentiment_tools.py`, `src/atlas/agents/research/sentiment.py`, and Stage 31's `artifacts/mutation/mutation-summary.md` and `verification.md` as models.

## Not yet verified (re-run in the new chat before any DONE claim)
Everything at stage level: brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, the final mutation count.
