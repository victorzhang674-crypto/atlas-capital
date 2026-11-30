# Hand-off 5 — Stage 32 Sentiment analyst agent — 2026-11-29

- **Original request (owner's words):** "Please plan, execute and audit stage 32." Then: "please re-audit the entire stage." Then, in part 5: "keep going, and determine what are the remaining work".
- **Stage / status:** 32 — Sentiment analyst agent — IN PROGRESS (parts 1–5 committed; part 6 continues)
- **Branch / worktree / last commit:** `claude/stage-32-planning-audit-02f852` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-32-planning-audit-02f852` · the `stage-32 (part 5): …` commit that adds this file (check `git log -1`; part 4 `4297e8b`, CI success run 46267164158). `main` = `origin/main` = `97e3c69` when part 4 was written (fetch to check).
- **Why the hand-off:** the part 5 chat was compacted (Rule 7.7); state rebuilt from git, the files and the scratch logs.

## Done so far (with evidence; details in `worklog.md` part 5)
- Rule 7.6 checks of part 4: as recorded; CI on `4297e8b` success.
- **Run-1 survivors (125) all read and classified:** `artifacts/mutation/survivor-diffs-1.txt`, `survivors-classified-1.tsv` (equivalent 53, equivalent in practice 2, removed code 4, gap 48 → tested, Stage 12 gap 16 → Backlog, defect 2 → R9).
- **R9** (defect, fixed test-first): `_band` in `research/sentiment.py` could name a band end the validator refuses; now each end is checked with the validator's own inequality. **R10**: no-op `kind="stable"` removed from `Sentiment.detail`. **R11**: tests for the 48 gaps (in `test_sentiment_tools.py`, `test_sentiment.py`, `test_sentiment_detail.py`). **R12**: the 16 Stage 12 survivors in PROGRESS.md › Backlog. `audit-report.md` R9–R12, Decisions log row and `docs/agents.md` updated.
- **Mutation run 2 on the final code:** 1,466 mutants; mutmut killed 1,375, 7 survived, 81 suspicious, 3 timeouts. Plain-process re-run of the 91 not killed (`classify.sh`): 88 re-run → 9 killed, 79 survived; the 3 timeouts are `_band_18/19/33` (`low = 1`, `low -= 1`, `high += 1`: the walk-in loop never ends, so they count as killed; the re-run was stopped on them). **Run 2: 1,387 of 1,466 killed (94.6%), 79 survived**. Logs: `artifacts/mutation/mutmut-run-2.txt`, `mutmut-results-2.txt`, `classify-log-2.txt` (exit 1 = killed, 0 = survived).
- Safe boundary: `ruff check .` clean; `ruff format --check .` 559 files formatted; `mypy src/atlas` no issues in 196 files; `tests/unit/agents tests/unit/data/sentiment tests/unit/data/test_view_pit.py tests/unit/core tests/unit/test_repo_docs.py -n 4` → 2363 passed (`artifacts/part5-boundary-tests.txt`).

## Current position
plan.md Task 10, mutation testing: run 2 done; its survivors are **not yet read or classified**.

## Next steps, in order
1. Rule 7.6 checks: `git status` clean, `git log -1` = the part 5 commit; `uv run pytest tests/unit/agents/research -q -n 4` green; CI on the pushed part 5 commit by full SHA.
2. Classify the run-2 survivors (those with exit 0 in `artifacts/mutation/classify-log-2.txt`). Most should match a run-1 row of `survivors-classified-1.tsv` (same function and the same change; mutant numbers can shift because `_band` and `detail` changed, so compare **diffs**, not numbers). Get each diff inside `$TMPDIR/s32/mutcopy` with `PYTHONPATH=$TMPDIR/s31/mutlib` and `from mutmut.mutation.diff_apply import get_diff_for_mutant`; save them to `artifacts/mutation/survivor-diffs-2.txt`. New `_band` survivors (`x__band__mutmut_5/11/14/15/25/28/29` survived) must be read closely: the new loop's bounds (`<` vs `<=`, `+1`/`-1`, `floor`/`ceil`) may be equivalent because the loop corrects them, or real gaps. Kill real gaps test-first; re-run those mutants with `classify.sh` (sync new tests into `$TMPDIR/s32/mutcopy/mutants/tests` first). Write `artifacts/mutation/final-survivors-classified.tsv`; finish `mutation-summary.md` (killed / total, %, the classes) and the "Coverage and mutation" section of `audit-report.md`.
3. Re-run coverage of the three modules (as in part 4: `artifacts/coverage.txt`) and confirm 100% / 100% / 100% after the R9–R11 changes.
4. Final runs, nothing else running: `zsh Planning/stages/stage-32-sentiment-analyst/artifacts/verify.sh` in the background (brief Verify, `uv run pytest -q`, `make check`, `make test-integration`; each to its own file in `artifacts/`; ~25 min).
5. Records: `verification.md` (ALL CRITERIA VERIFIED only if true, every criterion with evidence), PROGRESS.md (status `DONE`, checkbox, "Current stage" → 33, "Stages done" 32 / 66, "Last updated", Stage 32 handoff note and Verification evidence block as Stage 31's), plan.md Task 10 boxes, worklog.
6. Git (Rule 6A): review the staged diff; commit `stage-32: Sentiment analyst agent`; `git fetch`, merge `origin/main` if it moved; re-run `uv run pytest -q` + `make check` on the merged result; push the branch (`allowed_domains: github.com`); CI by full SHA (`curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>`, `allowed_domains: api.github.com`); fast-forward `main` in the owner's Terminal panel (the main checkout is not writable from the sandbox), run the merged-main checks, push `main`; CI on `main`; record hashes and CI (a records commit, then push and CI again).

## Open problems / suspicions
- No failing test. The live test can end `low_quality` (A3, Backlog); anchoring holds either way.

## Decisions taken and still owed
- Taken: D1–D9; A1, A2; R1–R12 (R9 fix by checking each end with the validator's inequality; Stage 12 survivors recorded, not fixed, as out of scope). Owed to the owner: nothing.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run …`; `LOKY_MAX_CPU_COUNT=4`; commits also need `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Scratch: `$TMPDIR/s32/mutcopy` (run-2 mutants in `mutants/`), run-1 mutants in `$TMPDIR/s32/mutants-run1`, mutmut libs `$TMPDIR/s31/mutlib`. If they are gone, rebuild as in hand-off 4 (rsync excluding `/.venv /data /.git /mutants /.context-guard /Planning __pycache__`, `mutmut-setup.cfg` → `setup.cfg`, ~66 min).
- mutmut: `cd $TMPDIR/s32/mutcopy && PYTHONPATH=$TMPDIR/s32/mutcopy/mutants/src:$TMPDIR/s31/mutlib LOKY_MAX_CPU_COUNT=1 <worktree>/.venv/bin/python -m mutmut run --max-children 4`; `mutmut results --all true` with `PYTHONPATH=$TMPDIR/s31/mutlib`; re-run with `W=<worktree> zsh artifacts/mutation/classify.sh LIST OUT` (each mutant ~2 min, 4 in parallel).
- Process substitution `<(...)` fails in the sandbox: use temporary files. Never run the full suite or `make check` while mutmut or `classify.sh` runs. Never `cd` into package or test folders. Main lake read-only. More: memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md`, `worklog.md` (parts 4–5), `artifacts/audit-report.md`, `artifacts/mutation/mutation-summary.md`, `survivors-classified-1.tsv`, then `src/atlas/agents/research/sentiment.py` (`_band`), `src/atlas/agents/tools/sentiment_tools.py`, and Stage 31's `verification.md` as a model.

## Not yet verified (re-run in the new chat before any DONE claim)
Everything at stage level: brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage after part 5, the final mutation count and classification.
