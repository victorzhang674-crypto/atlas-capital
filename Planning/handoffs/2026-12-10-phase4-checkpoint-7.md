# Hand-off 7 — Phase 4 checkpoint (Stages 29–36), Tier 4 — 2026-12-10

- **Original request (owner's words):** "Accept the 4 names; start Tier 4" (2026-12-10). This answers the Tier 3 report's question (1). Question (2), whether the sample theses become fixtures, is still open (Backlog); no fixture was made.
- **Why a hand-off:** the context guard reached 60% in the chat that continued [hand-off 6](2026-12-10-phase4-checkpoint-6.md), right after Tier 3 was finished, pushed and green.
- **Stage / status:** not a stage (Rule 7.3). The current stage stays **38 — Pod framework — `NOT STARTED`**. Tier 3 is done; its item 1 is closed with 4 of 18 names (owner's decision, Rule 1.4 waiver recorded). Tier 4: `NOT STARTED`.
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` at `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f`. The last commit is the one that carries this file. It sits on `30c9b88` "phase-4 checkpoint: Tier 3 records (git, CI)", which sits on `983977e` "phase-4 checkpoint: Tier 3".
  - The previous chat pushed this commit to the branch and fast-forwarded `main` on `origin` to it.
  - **CI on it was not checked** in that chat. Check it first: look it up by its full SHA (`git rev-parse HEAD`).
  - The main checkout's local `main` is at `30c9b88`. Fast-forward it to this commit through the Terminal panel, because the sandbox cannot write that working tree: `cd ~/Projects/atlas-capital && git merge --ff-only <sha>`.

## Done so far (with evidence)
- **Tier 3** is finished and recorded:
  - [report §8](../stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md#8-done-in-this-checkpoint-tier-3);
  - the Stage 36 worklog (the last three 2026-12-10 entries);
  - `PROGRESS.md` (Last updated, two Decisions-log rows, the Backlog).
- **Verification on `983977e`** (`artifacts/phase4-checkpoint-tier3-*.txt` in the Stage 36 folder):
  - `uv run pytest -q`: 8307 passed;
  - `make check`: exit 0;
  - every Verify command of Stages 24, 26 and 29–36: passed;
  - the three replays: offline;
  - integration: 48 passed;
  - secrets scan: 0 hits.
- **CI success:** `983977e` (runs 48536558813 and 48536570737) and `30c9b88` (runs 48540826785 and 48540836524).
- **The owner's decision is recorded:** report §8, the Stage 36 worklog, a Decisions-log row, the Backlog item (closed), and Stage 38's dated brief note 1 (the threshold still needs the owner's word).

## Current position
Tier 4 has not started. The report's §4 defines it: "Backlog lines that name Codex A1/A7/A8/A9 updated with this checkpoint's evidence."

## Next steps, in order
1. **Rule 7.6.**
   - Check the branch, a clean `git status` and `git log -3`.
   - Check CI on HEAD's full SHA (`curl -s -o $TMPDIR/ci.json "https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>"` with `allowed_domains: api.github.com`).
   - Re-run `uv run pytest -q` in the background (expect 8307 passed).
2. **Tier 4.** In `Planning/PROGRESS.md` › Backlog, read each line that names Codex A1, A7, A8 or A9: `grep -n "Codex audit 2026-12-03" Planning/PROGRESS.md`. They were lines 651–656 on `30c9b88`: A1 → 11/12, A7 → 31, A8 → 26/31–34, A9–A10 → 33/34. A4–A5 and A12 are already closed, and the Phase 4 checkpoint note on A7 is at line 653.
   - Bring each line up to date with this checkpoint's evidence: report §5 (Tier 1: A9 macro cache bound to its lake), §6 (Tier 2 items 1–2: A8 low-quality inputs visible and discounted; A1 main-lake legacy news re-timed), §7 (Tier 2 item 3: A7 sourced catalyst dates) and §8.
   - Say what is done and what residual stays open. For example: the A10 quant-bundle provenance half; A8 for invalid macro reports' views; A7 dates in summary prose. Use the closing style already in the file: `**DONE date (link):** note ~~old~~`, or append a dated note when a residual remains.
   - Change no code. If a line turns out to need code, leave it in the Backlog with the reason.
3. **Records.**
   - Report: a new §9 "Done in this checkpoint (Tier 4)", and mark Tier 4 in §4 as done.
   - `PROGRESS.md`: Last updated, and a Decisions-log row.
   - Stage 36 worklog: an entry. Put no stage working files anywhere (Rule 4).
4. **Verification.** Since only Planning files change: `uv run pytest -q` and `make check`; integration is not needed for records-only changes, but say so. Save the outputs under the Stage 36 `artifacts/` as `phase4-checkpoint-tier4-*.txt`.
5. **Git (Rule 6A).**
   - Review the staged diff, then commit `phase-4 checkpoint: Tier 4` with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Use `UV_CACHE_DIR` and `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
   - Push with `git push origin HEAD:refs/heads/claude/musing-dewdney-1bcc3f` (`allowed_domains: github.com`; this works from the sandbox now).
   - Check `git merge-base --is-ancestor origin/main HEAD`, then `git push origin HEAD:refs/heads/main`.
   - Check CI on both runs by full SHA.
   - Fast-forward the main checkout through the Terminal panel (`run_in_terminal` with `cwd` set to the worktree, and the command `cd`s first).
   - Record the hashes and CI results in the Stage 36 worklog (a records commit, then check CI on it too).
6. **Report to the owner.**
   - What Tier 4 closed and what stays open.
   - That the Phase 4 checkpoint is then complete.
   - That the next step is Stage 38: its brief note 1 needs the owner's word on the 0.55 threshold (no full sample exists: keep 0.55 knowingly, or another rule), and note 2 asks for synthetic SHORT and FLAT theses.
   - Question (2), fixtures from the sample, was not answered; mention it once.

## Open problems / suspicions
- The DeepSeek balance is empty: no live calls.
- `record_bundles.py`'s `_readme` would undo the hand-corrected bundle READMEs if its `replay` step were run (Backlog).

## Decisions taken / owed
- Taken by the owner: accept the 4-name sample (Rule 1.4 waiver); start Tier 4.
- Owed: fixtures from the sample (unanswered); Stage 38's threshold (at Stage 38).

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 uv run …`. Never `python -m pytest`; never `ruff format` on `Planning/`.
- The serial suite takes about 11–16 min. Run it in the background and wait with a `Bash` until-loop.
- GitHub (`github.com`, `api.github.com`) is reachable from the sandbox with `allowed_domains`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, report §4 and §5–§8, the Backlog lines named in step 2.

## Not yet verified (re-run before any DONE claim)
CI on the commit carrying this file; the gate suite on it.

## Note added 2026-12-10, during Tier 4
The fixtures question is answered: "Accept the 4 names, no fixtures" (owner, relayed through the sessions of this checkpoint). The lines above that call it open or unanswered are the state when this file was written. The records are in the Stage 36 worklog (Tier 4 entry) and report §9.
