# Hand-off 12 — Stage 42 (part 9 → part 10), orchestrator — 2026-12-24
- **Original request (owner's words):** "please plan, execute and audit stage 42" (2026-12-17); "please continue with stage 42 until completion" (2026-12-23); "Start part 9" (2026-12-24, in the part 7 chat). No message typed by the owner came in the part 9 chat.
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 9 ends here)
- **Role of the next chat:** orchestrator, `claude-opus-5-6` at `xhigh`, ultracode mode (Rules 9.1, 9.8). It never executes.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · this worktree · `27b1e0b` when this was written, pushed. The executor commits on top of it, this file included.
- **Why now:** 254,717 tokens, read from this chat's transcript.

## Done in part 9
- Task 6d item 1 accepted by reading the code, not re-running it. That missed a platform difference: CI on `64e1b5e` was still running and then went red.
- Executor `local_4ba31b37-8d44-476e-995c-93055964986c` (`s42-exec-6d-2`) did items 2–7, the missing tests and the fault proof (`artifacts/task-6d/fault-proof.md`: 88 faults, 74 killed, 14 survivors each with a reason). It reports 1472 tests in `tests/unit/portfolio` passed on the Mac, mypy and ruff clean.
- CI was red on `64e1b5e` and `34e49ad` (confirmed through the API). The executor names the cause: OSQP ends `user_limit` on Linux on two large slack fixtures that it solves on the Mac.
- The orchestrator read the source diff `64e1b5e..27b1e0b`, the new slack tests and the fault table: accepted, nothing to change. No workflow was run and none is running.

## Decisions taken in part 9
- No test may assert that OSQP converges on a hard pod (`plan.md`, Task 6d item 1, "Amended (part 9, after CI)"; it also binds Tasks 7, 8, 12 and 13). `optimizer.py` and the tolerances did not change for this.
- "5 of 57 slack-cap cases return no book" is a Mac number; the Linux rate is not measured. Accepted as fail-safe, because OSQP is tried only after Clarabel and SCS. A Backlog row holds the proximal-point idea.
- The executor pushes and checks CI after Task 7 and again after Task 8, not only at the end of P2, to catch platform differences early.

## Current position
- CI on `27b1e0b` had not finished when this was written. Green there ends P1; red comes first.
- **Corrected the same day:** P2 has not started. `s42-exec-6d-2` is past 60% of its context and does not take Tasks 7 and 8. It waits for CI on `27b1e0b`, records it, writes `handoff-13.md`, commits both hand-offs, pushes and stops. A fresh executor does Task 7, then Task 8, then reports; Task 9 waits for their review.
- Auto mode refused this chat's attempt to start part 10 (category "Destructive or Unwanted Actions"); it was not retried. The owner was asked in the part 9 chat.

## Next steps, in order
1. Confirm role, model and effort; Rule 7.6 checks. New commits or edits by `s42-exec-6d-2` are explained by this file.
2. In your first turn, while the app allows it, start one executor (`claude-sonnet-5-6`, `medium`) on Tasks 7 and 8. First make sure `s42-exec-6d-2` has finished: two writers never share files. Give it the items under "Open problems" and the CI rule above, and have it read `handoff-13.md`.
3. Check CI on `27b1e0b` or its successor (public API with `curl`; `gh` fails in the sandbox).
4. When Tasks 7 and 8 are reported: review them with a workflow (Rule 9.8), above all Task 8 (two levels, netting, fail-safe), and decide the findings in `plan.md`. Then Task 9 and the full suite, which end P2.
5. P3–P6 as `plan.md` says, then the auditor (`claude-sonnet-5-6`, `high`). After `PASS`: `DONE`, merge into `main`, the checks on the merged result, push, CI (Rule 9.5).

## Open problems, decisions owed
- Task 7: fault #51 of Task 5b; G17 (a pinned held name against a turnover cap); Q03 (ADV binding, OSQP alone). Task 8: pin `_TIE_BREAK` (K03).
- Tasks 8 and 13: OSQP's speed (`artifacts/task-6d/osqp-measure.md`). Task 16: four partial branches in `constraints.py`.
- With the owner, not blocking: the risk-model bias question (`handoff-9.md`).

## Role sessions
- Finishing P1's records only: executor `local_4ba31b37-8d44-476e-995c-93055964986c`.
- Part 9 orchestrator: `local_231ef96d-3802-4824-880c-48cf210a114e`. All earlier Stage 42 chats are finished with the stage.

## Environment notes
- As in `handoff-8.md`. `start_session` works on the first turn of a chat that another session started; on later turns begun by a session's message it has been refused. The fallback is the `Agent` tool with the role's model and effort (Rule 9.2.5).
- These chats start at 146,000 tokens. Read this chat's real size from the last `usage` entry in its transcript under `~/.claude/projects/`; no context-guard message had come by 254,717. The reads that cost most here were `list_sessions`, whole source files and long diffs.

## Files to read first
`Project.md`, the head of `Planning/PROGRESS.md`, this file, `plan.md` ("How to work", then the current task), the end of `worklog.md`.

## Not yet verified
CI on `27b1e0b`; the full suite, `make check` and integration on anything after `ca39a0a`, except through CI; Tasks 7–17. The full verification is re-run before any `DONE` claim.
