# Hand-off 6 (executor) — Stage 42 — 2026-12-23

- **Role:** executor (`claude-sonnet-5-6`, medium). Chat: `local_8107eee4-e692-4f19-9c33-6816b87761fb`. Orchestrator: `local_fe2535e4-9ed2-44e9-884b-d352efb4bbc7`.
- **Why:** context guard at 60% (Rule 7, Rule 9.6).
- **Original request (orchestrator):** finish Task 5b, fix the integration failure, merge `main`. Do not start Task 6. Do not edit `plan.md`, `brief.md` or hand-off files. Never stash, reset, rebase, amend, force-push or switch branches.
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 5).
- **Branch / worktree:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93`. You are the only writer there.

## Done (with evidence)
- `73567f5` Task 5b: see `worklog.md`, entry "Task 5b".
- `a109f7e` integration fix: see `worklog.md`, entry "CI failure on `c225900`". Unit (core, portfolio, floors) 2459 passed; mypy, ruff, format exit 0; `make test-integration` 53 passed, 15 skipped, exit 0.
- Checked: CI on `main` `43f0351` succeeded (run 51408879201), so it may be merged.
- Read: `main` adds Rule 9.8 and the first orchestrator bullet of 9.6 (orchestrator in ultracode mode; executor agents in workflows). Records and rule files only.

## Current position
Step 3 of the task (merge `main`) has not started. `HEAD` is the commit of this file on top of `a109f7e`. `origin` is still at `c225900`: nothing has been pushed.

## Next steps, in order
1. Confirm the state (`git status` clean, `git log`, `main` = `43f0351`, or re-check CI if `main` moved).
2. `git merge main`. Expect one conflict, `Planning/PROGRESS.md` (Decisions log and Backlog): both sides only added rows, so keep both.
3. On the merge commit run `uv run pytest -q`, `make check` and `make test-integration`, in the background, one at a time, output under `Planning/stages/stage-42-optimizer/artifacts/` (write to `$TMPDIR` first). Change no code while they run.
4. All green: record hashes and results in `worklog.md`, commit, push normally, confirm with `git ls-remote` that `origin` has `HEAD`. Look up the CI run for the full SHA and report its state; wait at most 30 minutes.
5. Report to the orchestrator: commits first, then the root cause (worklog), each check's last line and exit code, CI state with full SHA, open questions, anything not done or not verified.

## Open
- Fault #51 (dropping a soft family drops `single_short`) is owed by Task 7; it is in the worklog.
- Not yet verified: full suite and `make check` (on the merged result), CI.

## Environment
- Prefix `uv`, `make`, `git commit` with `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Network: `api.github.com` for CI (public API: quote the URL; job logs need admin, so use `gh run view <id> --repo victorzhang674-crypto/atlas-capital --log-failed > /tmp/claude-501/<file> 2>&1` in the Terminal panel), `github.com` for the push.
- `ruff format` excludes `Planning/`. Never run it there by name.
- No background job is running.

## Files to read first
`Project.md`, `Planning/PROGRESS.md` (first 12 lines), this file, `worklog.md` (last two entries).
