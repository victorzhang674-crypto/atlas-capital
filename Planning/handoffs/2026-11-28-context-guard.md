# Hand-off 1 — Context guard for Project.md Rule 7 (no stage) — 2026-11-28

- **Original request (owner's words):** "the starting a nested chat seems not being implemented, can you help me to fix this problem of not starting a nested chat after the context is full? for instance, for the stage 31 chat"
- **Stage / status:** no stage (a governance/tooling fix requested by the owner; current stage in PROGRESS.md is 32 — Sentiment analyst agent — NOT STARTED). This task is IN PROGRESS (part 1 done).
- **Branch / worktree / last commit:** `claude/context-guard`, in the main checkout `/Users/zzjsmacbookair/Projects/atlas-capital` (it was switched there from `main`), at `f96e350` "planning (part 1): context guard hooks for Project.md Rule 7", plus the commit that adds this file. `main` is still at `b176c33` and level with `origin/main`.
- **Why this hand-off happened:** the new guard fired in the original chat ("Planning (fork)", `local_930b76ac-b309-4a87-b9f2-85a82c8aeb6d`) at ~574k tokens and kept saying HAND OFF NOW. This file is Rule 7 being followed.

## Diagnosis (done, with evidence)
- Stage 31 transcript: `~/.claude/projects/-Users-zzjsmacbookair-Projects-atlas-capital--claude-worktrees-stage-31-planning-audit-b487ce/49f75e98-79eb-4879-8f08-a7189b7d53f8.jsonl`.
  - One auto-compaction at 2026-11-29T04:22:02Z: `preTokens` 538,794, `postTokens` 27,162, model at the time `claude-sonnet-5-5`.
  - The context had grown to about 536k with **no warning entry of any kind** delivered to the AI.
  - The AI never called a session tool and wrote no hand-off. The compaction summary did not mention Rule 7, and the chat simply continued.
- **Root causes:**
  1. The AI cannot see its own context size.
  2. Nothing told it a compaction had happened.
  3. Rule 7.4 did not name a call that actually starts a chat. `own_initiative` only shows a card; `hand_off_to_session` forks the full conversation.

## Done so far (with evidence)
- `tools/context_guard.py` (standard library only, run with the system `python3`) and `.claude/settings.json` hooks:
  - `PostToolUse` and `UserPromptSubmit`: read the context size from the last main-chat assistant `usage` in the transcript. A warning goes out once at 60% of the compaction point. "HAND OFF NOW" goes out at 75% and repeats every 5 tool calls (on PostToolUse as `decision: block` plus a reason), until `mcp__ccd_session__start_session` is called.
  - `PreCompact`: saves a snapshot to `.context-guard/` (gitignored).
  - `SessionStart` with matcher `compact`: announces Rule 7.7, with a one-time fallback on the next activity if that hook does not run.
- Project.md Rule 7: new item 0 (the guard), item 1 (obey the guard), item 4 (the exact `start_session` call: `user_asked`, `fresh`, `use_worktree: false`; never `hand_off_to_session` or `own_initiative`; what to do when a start is refused on a notification-started turn), and item 7 (snapshot and transcript).
- `.gitignore`: `.context-guard/`.
- `tests/unit/test_context_guard.py`: 19 tests. Together with `tests/unit/test_repo_docs.py`, 21 passed. ruff, ruff format and `mypy --strict tools/context_guard.py` are clean.
- **Replay on the real Stage 31 transcript** (369 assistant steps, cut after each one): first warning at 324,296 tokens (line 639), first urgent at 407,222 (line 924), and 185 assistant steps of room left before the real compaction. `read_context` takes about 29 ms on the full 7 MB transcript.
- **Live proof:** in the original chat the PostToolUse hook fired on Edit and Bash calls (574,296 → 586,451 tokens) with the urgent message. Hook wiring and JSON output therefore work in the desktop app.

## Next steps, in order
1. Rule 0. Then check the state: `git -C /Users/zzjsmacbookair/Projects/atlas-capital branch --show-current` should be `claude/context-guard`; `git status --short` should be clean; `git log --oneline -3` should show this hand-off commit, then `f96e350`. Run `uv run pytest -q tests/unit/test_context_guard.py`, which should give 19 passed.
2. `Planning/02-stage-protocol.md`:
   - §2 item 9: say that context-guard messages trigger the hand-off and are obeyed at once.
   - §7 step 6: give the exact `start_session` call from Rule 7.4 (and "never `hand_off_to_session`").
3. `CLAUDE.md`, the "Throughout:" line: add "obey `[context-guard]` messages at once".
4. `Planning/PROGRESS.md`:
   - A Decisions log row (2026-11-28, "32 (before start)"): the diagnosis, the fix, the replay numbers and the owner's words above.
   - A Backlog row: the compaction point is model-dependent. The original Opus 5.5 chat passed 586k without compacting, while Stage 31 (Sonnet 5.5 at the end) compacted at 538,794. The default of 538,000 is therefore conservative (early hand-offs). Measure it per model and add per-model defaults; the `ATLAS_CONTEXT_COMPACT_AT` override already exists.
5. Commit those as `planning (part 2): context guard records and protocol`, with the Rule 6A checks.
6. `git switch main && git merge --ff-only claude/context-guard`, then run `uv run pytest -q` and `make check` on `main`. Run them in the background, with output to the scratchpad, and read the summary lines; grep `passed|failed`, because nanobind "leaked" warnings come at the end. Both must be green.
7. Push with `git push origin main claude/context-guard` (Bash `allowed_domains: github.com`) and confirm level with `git status -sb`. Then check CI on the full SHA:
   - `curl -s -o ci.json "https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>"` (`allowed_domains: api.github.com`);
   - wait in a background until-loop until every run's status is completed, and require the conclusion to be `success`.
8. Leave the main checkout on `main`. Report to the owner what was wrong, the fix, the replay and live evidence, and the limitations:
   - the hooks only act in chats whose checkout contains this commit (older stage worktrees need `main` merged in);
   - a running chat may need restarting before it loads new settings;
   - the compaction point depends on the model.

## Open problems / suspicions
- The real compaction point for Opus 5.5 is unknown (see step 4). Hand-offs may come earlier than strictly needed, which is the safe side.
- Not tested live: the `PreCompact` and `SessionStart(compact)` hooks (they need a real compaction) and a real `start_session` launched by a hand-off. This hand-off itself is the first real `start_session`.

## Decisions taken / owed
- Decided: the script lives in `tools/` so `make check` lints it (ruff skips `.claude/`).
- Decided: snapshot names use the transcript's modification time, because the project bans wall-clock reads outside `atlas.core.clock`.
- Decided: the end-of-file-fixer hook was skipped (`SKIP=end-of-file-fixer`) for the `f96e350` commit only, because the sandbox denies writing `.claude/settings.json`; the file was checked to end with exactly one newline. Do the same whenever `.claude/settings.json` is staged.
- Owed to the owner: nothing.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 uv run …`. Commits: `PRE_COMMIT_HOME=$TMPDIR/pre-commit` (plus `SKIP=end-of-file-fixer` only when `.claude/settings.json` is staged).
- The main checkout is writable from the sandbox, including `.git`. `.claude/settings.json` is not writable from Bash, but the Write and Edit tools work.
- `make check` takes about 3–5 min; serial `uv run pytest -q` takes about 5–9 min.

## Files to read first
`Project.md` (Rule 7), `Planning/PROGRESS.md`, this file, `tools/context_guard.py`, `tests/unit/test_context_guard.py`, `.claude/settings.json`, `Planning/02-stage-protocol.md` §2 and §7.

## Not yet verified (re-run in the new chat before any "done" claim)
- Full `uv run pytest -q` and `make check` with the new tests, on the merged `main`.
- CI on the pushed commit.
