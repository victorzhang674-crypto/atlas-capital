# Hand-off 7 — Stage 42 orchestrator — 2026-12-24 00:15 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17); "please continue with stage 42 until completion" (2026-12-23); "Continue" (typed in this chat, 2026-12-23 23:50 UTC, after a usage-limit pause). No review pause (Rule 9.5.2). This waives no criterion.
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 5, execution). Part P1: Tasks 0b–5 and 5b done; Task 6 not started.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · `ce4926f` when this was written, with a merge of `main` (`43f0351`) in progress on top. `origin` was still at `c225900`.
- **Role handing off:** orchestrator, "Continue Stage 42 (part 5) — orchestrator" (`local_fe2535e4-9ed2-44e9-884b-d352efb4bbc7`), `claude-opus-5-6` / `xhigh`.
- **Why now:** this chat was compacted at 00:12:13 UTC, at 316,134 tokens, before the context guard warned. Written after the compaction, from git, `worklog.md`, `plan.md` and the executors' reports (Rule 7.7).

## A job is still running in the old chat
One executor (an `Agent` subagent, `claude-sonnet-5-6` / medium, the **only writer**) is merging `main`, then runs `uv run pytest -q`, `make check` and `make test-integration` on the merged result, records, pushes, and waits up to 35 minutes for CI. Expect about 75 minutes from 00:12 UTC. **Do not archive or stop the old chat before it has ended,** and start no other writer until then.

It ends in one of two ways. Read which from disk; its report goes to the old chat, which will not act on it:
- **Done:** a commit `stage-42 (part 5): merge main (Rule 9.8), post-merge checks`, its `worklog.md` entry, and `artifacts/merge-*-<sha>.txt` with exit codes; `git ls-remote` shows that commit on `origin`.
- **Report:** `merge-report.md` in `~/Library/Application Support/Claude/side-session-notes/local_154b734e-d720-4063-b6cd-9458de8fb785/`. It was asked to write its full final report there, CI result included, whether it succeeded or not. When that file exists, the job has ended.

It was also asked to commit this file with its record commit.

## Done in this part (with evidence; details in `worklog.md`)
- **Task 5** `1a6a5fe`: constraint set, numpy check, first cvxpy families, the oracle. 2363 passed (executor's report). I read `constraints.py`.
- **Reviews of Tasks 2–5:** no wrong number, no breached limit; 51 of 91 injected faults survived the tests. Raw results: `artifacts/step-reviews/tasks-2-5-journal.jsonl`.
- **Task 5b** `73567f5`: all findings fixed except T4-2 (Backlog). The fault → test table is in the worklog. One fault is still alive, #51 ("dropping any soft family drops `single_short`"): **Task 7 owes its test.**
- **CI failure on `c225900`** (run 51401576019, 7 errors in `test_phase2_run.py`): root cause and fix in `a109f7e`. I read the diff. Integration 53 passed, 15 skipped; unit 2459 passed; mypy and ruff clean (executor's report).
- CI on `main` `43f0351`: success, run 51408879201 (executor's report).

## Decisions taken in this part
- `plan.md` amended, all marked "(part 5)": Task 5b; `restrict` and the single solver chain (Task 6); `soft_expressions` (Task 7, reused by Task 10); pod builders in Task 8; OSQP and build-time measurements (Task 13); real booleans in `market_inputs` (Task 14); breach names of the exact bounds and finite relaxed values (R10); `etf_sectors` is a whole collection (R14). No limit or acceptance test was loosened.
- **New standing rule:** every step that touches `src/atlas/core` or `config/` runs `make test-integration` before its commit is pushed.
- **Rule 9.8 (ultracode)** is on `main` and I follow it: workflows for the orchestrator's own planning and reviews, read-only on the repository, Opus at `xhigh` by inheritance, one at a time. Executor agents inside a workflow need `claude-sonnet-5-6` / `medium`.
- **How roles start:** `start_session` works on a turn the owner typed. On turns begun by a message or a notification, use the `Agent` tool with `model: sonnet`, `effort: medium` (Rule 9.2.5).

## Next steps, in order
1. `get_session` "self" → `claude-opus-5-6` / `xhigh`; Rule 7.6 checks. The merge executor explains a merge in progress, new `artifacts/merge-*` files and new commits.
2. Wait for it (a background `Monitor` on `merge-report.md` and on `git log`). Then check: every row of both sides is in `PROGRESS.md`; the three outputs end with exit code 0; `origin` has HEAD; CI on that full SHA. If something failed, decide the fix.
3. **Task 6** with a fresh executor: `restrict` first, then one solver chain, then (a)–(l). Its brief should say: count every Clarabel result at 1e-10 that is `optimal_inaccurate` and do not loosen tolerances; a non-finite solution is a failed solver; add `atlas.portfolio.optimizer` to the mypy override; ask when a closed form disagrees.
4. After Task 6, a read-only review workflow (correctness; test strength by injected faults), triage, fixes test-first. Then the end of P1: push, CI.
5. P2 (Tasks 7–9), P3 (10–13), P4 (14–15), P5 (16), P6 (17) as in `plan.md`, each large task with its own executor and a review after each step. The full suite runs at the end of P2, P4 and P6.
6. Auditor (`claude-sonnet-5-6`, `high`). After `PASS`: `DONE`, merge into `main`, checks on the merged result, CI (Rule 9.5).

## Reading budget
`Project.md` (automatic), the head of `PROGRESS.md`, `brief.md`, this file, and `plan.md` (R1–R18 and the current part; not the findings tables). Skip hand-offs 1–6. Read `src/atlas/portfolio/constraints.py` before triaging Task 6. **Compaction now came at 316k tokens** (earlier: 341k and 381k), and a chat starts at roughly 100k: plan your own hand-off at about 240k.

## Open problems, and what is owed to the owner
- **Risk-model bias:** with the owner since 2026-12-23, no answer yet. It does not block. Do not ask again unless it starts to.
- OSQP was seen to stop at its iteration limit after 22–25 s on 512 names (a reviewer's own objective). Task 13 measures it.
- No failing tests are known.

## Role sessions
- **Merge executor:** the running subagent above.
- **Executor** `local_8107eee4-e692-4f19-9c33-6816b87761fb` (Task 5b, CI fix): handed off (hand-off 6), stopped.
- **Executor** `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`: stopped (hand-off 4).
- **Auditor:** none yet.
- **Earlier orchestrators,** finished: `local_5aadd5fb-…` (the owner sometimes types there), `local_c9dfc17f-…`, `local_e5aa6ff0-…`, `local_154b734e-…`, and this chat once the next one has started.
- `local_930b76ac-b309-4a87-b9f2-85a82c8aeb6d` ("Planning (fork)") changed the rule files on `main` for the owner; it is not part of this stage.

## Environment notes
- `uv` prefix: `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`. Push with `allowed_domains: github.com`; CI through `api.github.com`; CI job logs with `gh run view <id> --log-failed` in the Terminal panel.
- The full suite takes 16–19 minutes, `make check` 12, integration 5, CI about 40. Nothing else heavy may run at the same time: the suite has wall-clock tests.

## Not yet verified
The full suite and `make check` on anything after `3168274`; CI on anything after `3778f71`; the merge result; Tasks 6–17. The full verification is re-run before any `DONE` claim.
