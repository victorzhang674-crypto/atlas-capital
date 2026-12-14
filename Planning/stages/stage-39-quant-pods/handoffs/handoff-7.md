# Hand-off 7 — Stage 39 — 2026-12-14
- Original request (owner's words): "please plan, execute and audit stage 39." (part 7 started on the owner's "Start part 7")
- Stage / status: 39 — Systematic & Stat-Arb pods — IN PROGRESS (part 7 done; continue as part 8)
- Branch / worktree / last commit: `claude/eloquent-nash-85e90f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/eloquent-nash-85e90f` · the commit "stage-39 (part 7): survivor re-run, A9, mutation summary" (check `git log -1`)
- Written by: Claude Code session 2767206b-7aec-4432-9ae9-3970b0f4ffd2 (part 7), which continued hand-off 6.
- Continued by: Claude Code session 3de95fc7-46cd-431e-9508-aaa2dff3d1c4 (part 8, app session started by local_0a069ce4-d8cc-4e19-9266-d35a2048c157), 2026-12-14.
- Done so far (evidence in `worklog.md` "Chat 6"):
  - CI of `27ac45d` (part 6): run 49213615136 success.
  - Mutation testing is finished: **1,997 of 2,072 detected (96.4%), 75 equivalent with reasons**, in `artifacts/mutation/mutation-summary.md`. Steps:
    - the 252 survivors re-run (170 killed by the part-6 tests);
    - a second reading of every equivalence reason (6 were wrong);
    - 7 more kills from the part-7 tests;
    - the 75 equivalents re-run against the part-7 tests (all survive);
    - `sector_quotas` mutated again after A9 (81 killed, 6 timeout, 1 equivalent).
  - **A9** fixed test-first: `sector_quotas` refuses a negative cap (`src/atlas/agents/pods/systematic.py`; test `test_a_negative_cap_is_refused`). It is the only source change since `63d3142`.
  - Tests: 6 new and 2 strengthened in `tests/unit/agents/pods/test_systematic_edges.py` / `test_statarb_edges.py`. `pytest tests/unit/agents/pods -n 4` → 409 passed; ruff check/format clean (700 files); mypy clean (235 files).
  - plan.md Tasks 8 and 9 ticked (done in part 4).
- Current position: plan.md Task 10. Mutation and audit done; the final checks and records not done.
- Next steps, in order:
  1. Rule 7.6 checks. CI of the part-7 commit by full SHA (`curl -s -o $TMPDIR/ci.json "https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>"`, `allowed_domains: api.github.com`).
  2. Final checks, nothing edited while they run, in the background: `zsh Planning/stages/stage-39-quant-pods/artifacts/task10-checks.sh Planning/stages/stage-39-quant-pods/artifacts` (with `UV_CACHE_DIR=$TMPDIR/uv-cache-s39`). It writes `verify-pods.txt`, `pytest.txt`, `make-check.txt`, `make-test-integration.txt` and `coverage.txt`, each with its `exit N`; expect ~45–60 min. Read each file's `exit` line, not the task's exit code. Coverage target 100% for `systematic.py` and `statarb.py` (A9 adds one branch, covered by its test).
  3. Tick plan.md Task 10's four items once their evidence exists (coverage and mutation, self-audit A1–A9, checks, records).
  4. `verification.md`, following Stage 38's format, ending "ALL CRITERIA VERIFIED". Criteria:
     - deterministic outputs — `test_same_input_gives_the_same_proposal`, `test_two_cold_pods_give_the_same_proposal`, the re-draft tests;
     - hold band reduces turnover — `test_hold_band_reduces_turnover`, the band/no-band pod tests, the smoke run (−37.6% names traded);
     - dollar-neutral per pair — `test_a_daily_run_proposes_dollar_neutral_pairs_on_every_session`, the smoke run.
     Check that the test names exist (`grep`) before quoting them. Also list coverage, the mutation result and the smoke run (`artifacts/smoke/`).
  5. `PROGRESS.md`:
     - status DONE, Stages done 39, Last updated, the Stage 39 handoff note in Stage 38's format with its evidence block;
     - Decisions log: Chat 3's decisions (hand-off 3), A8, the hold-band entries cap from part 2, the restored-book cold start, and A9 with the mutation result;
     - Backlog: (1) Stage 41 places Systematic views as residual sector-relative returns (R5); (2) Stage 54: NW lags of a mixed seed/journal IC history (worklog A8); (3) Stage 55/56: persist the journal and the pair book; (4) the pair's stored `intercept` depends on the replay's history start, unused today; make it anchor-free, or drop it, before anything reads it (worklog Chat 6).
  6. Commit `stage-39: Systematic & Stat-Arb pods` (Rule 6A: staged diff review, `PRE_COMMIT_HOME=$TMPDIR/pre-commit UV_CACHE_DIR=$TMPDIR/uv-cache-s39`). Then:
     - `git merge-base --is-ancestor main HEAD`, then fast-forward `main` with `run_in_terminal` (`git -C ~/Projects/atlas-capital merge --ff-only claude/eloquent-nash-85e90f`, cwd = the worktree);
     - merged-result checks: `uv run pytest -q` and `make check` on that commit;
     - push `main` and the branch (`allowed_domains: github.com`) and check CI by full SHA;
     - record the hashes in `worklog.md` / `verification.md` / `PROGRESS.md` (a records commit, pushed, CI checked too).
- Open problems / failing tests / suspicions: none failing.
- Decisions: A9 (refuse negative caps; recorded in worklog Chat 6). None owed to the owner.
- Environment notes:
  - As hand-off 4: `UV_CACHE_DIR=$TMPDIR/uv-cache-s39 UV_NO_SYNC=1`; never `cd` into a repo sub-folder in Bash.
  - The shell is zsh: `export -f` does not reach `bash -c`, so put such loops in a bash script.
  - The mutant copies `/tmp/claude-501/s39/mutcopy` and `mutcopy2` are no longer needed for evidence (results saved under `artifacts/mutation/`).
- Files to read first: Project.md, Planning/PROGRESS.md, this file, Planning/stages/stage-39-quant-pods/{brief.md,plan.md,worklog.md,verification.md}, artifacts/mutation/mutation-summary.md, Stage 38's verification.md and PROGRESS handoff note (format).
- Not yet verified (must run in the new chat before any DONE claim): the Verify command, `uv run pytest -q`, `make check`, `make test-integration`, coverage on the final source, merged-result checks, CI of the part-7 and final commits.
