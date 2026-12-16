# Hand-off 1 — Model roles (orchestrator, executor, auditor) in Project.md (no stage) — 2026-12-16

- **Original request (owner's words, verbatim):** "i want you add something in the project.md. it is about using models: firstly, there is an orchestrator who is in charge of the planning work, making decisions and advisors. when the executors cannot make decisions, the orchestrators can help me executors to make decisions to make the project to maximize its efficiency and effectiveness. it is like a manager and the brain of the tasks. the model of orchestrator is Opus 5.5 Extra. the orchestrator never executes itself, only serving as a decision-making, planning and advising model. secondly, there is a executor which listens to the orchestrators and actually execute the tasks and to do things and listens to the orchestrator. when they faces problems, they would ask the orchestrators for help. the executors uses sonnet 5.5 medium. last but not least, there is auditor, which is in charge of the auditing work of the entire stage, to make sure the plan matches the output of the stage and to make sure the codes can run and there is nothing missing. the auditor model is sonnet 5.5 high. to add these to the project.md. so that in the next stage, the stage can select models to do things."
- **Stage / status:** this task belongs to no stage (an owner-requested governance change). Current stage in PROGRESS.md: **41 — Views → Black-Litterman posterior — NOT STARTED**. Do **not** start Stage 41.
- **Branch / worktree / last commit:** `claude/model-roles`, in the main checkout `/Users/zzjsmacbookair/Projects/atlas-capital`, cut from `main` at `54fe643` "stage-40: records (merge, merged-result checks, CI)". This hand-off file is the only commit on it.
- **Why this hand-off:** the owner's request arrived in the "Planning (fork)" chat (`local_930b76ac-b309-4a87-b9f2-85a82c8aeb6d`) when its context guard read ~611k tokens (114% of the compaction point). Rule 7 forbids taking new work there, so nothing was drafted. The whole task is yours.

## Done so far
Nothing besides this file.

## Next steps, in order
1. **Rule 0, then the Rule 7.6 checks.**
   - List linked sessions and make sure no other chat is continuing this hand-off.
   - The branch is `claude/model-roles`, `git status --short` is clean, and `git log --oneline -2` shows this hand-off commit on top of `54fe643`.
2. **Get the facts right before writing (Rule 8).** Use the `claude-api` skill and the session tools' own descriptions. Confirm:
   - **The exact model IDs:** `claude-opus-5-5` and `claude-sonnet-5-5` are what the session tools report.
   - **What "Extra" means.** The effort levels offered are `low` / `medium` / `high` / `xhigh` / `max`; "Extra" most likely means `xhigh` (extra high). If it is genuinely unclear, ask the owner in one short question; otherwise state the reading in the report.
   - **How roles are actually selected in this app:**
     - `mcp__ccd_session__start_session` takes `model` and `effort`, but only "same family or cheaper than yours" and "effort at or below yours". So the **orchestrator chat must itself run as Opus 5.5 at xhigh** to start Sonnet executor/auditor chats.
     - The `Agent` tool takes `model` (and `effort` only when instructions such as Project.md explicitly ask for it).
     - A chat's own model and effort are set by the owner or with `mcp__ccd_session_mgmt__set_session_model` / `set_session_effort`. Check what those allow.
3. **Draft a new rule in `Project.md`,** e.g. "Rule 9 — Model roles: orchestrator, executor, auditor". It must faithfully say what the owner asked:
   - **Orchestrator** (Opus 5.5, effort "Extra" = xhigh as confirmed):
     - plans (writes the stage's `plan.md`), makes decisions and advises; it is the manager and brain of the stage;
     - it never executes: no code or test edits, no running builds, checks, backfills or git operations. Reading files and status to decide is fine;
     - it assigns tasks to executors, answers their questions, and resolves blockers and collisions (Rule 3);
     - it decides the Rule 8 trade-offs.
   - **Executor** (Sonnet 5.5, medium effort): carries out the orchestrator's tasks (code, tests, commands, git, records under Rules 1, 2, 2A, 6, 6A). It follows the orchestrator, and when it faces a problem or a decision it cannot make, it asks the orchestrator instead of guessing.
   - **Auditor** (Sonnet 5.5, high effort):
     - audits the entire stage independently: the output matches `plan.md` and `brief.md`, the code runs (re-runs the verification itself), and nothing is missing;
     - reports findings to the orchestrator;
     - a stage cannot be `DONE` until the auditor's audit has passed and is recorded in `verification.md`. Reconcile this with Rule 1.
   - **Mechanics:**
     - which tool starts each role, and with what model and effort;
     - how executors reach the orchestrator (SendMessage to the session that started them, or the return value of an Agent subagent);
     - where the roles' outputs are recorded (the stage folder, Rule 2A);
     - what happens if a role's model is unavailable (stop and ask the owner; never silently substitute a weaker model — Rule 8).
   - **Interplay:**
     - Rule 7 (which role starts a continuation chat, and with which model; a continuation keeps the role of the chat it continues);
     - Rule 4 (the gate check is done by the executor and confirmed by the orchestrator);
     - the owner's standing preference that a stage is planned and executed in one go, without a review pause.
4. **Update the protocol to match:**
   - `Planning/02-stage-protocol.md` (kick-off prompt §1, §2 "Inside the chat", §3 Definition of Done: auditor sign-off);
   - the `CLAUDE.md` stage workflow lines;
   - the quick checklist at the end of `Project.md`;
   - a Decisions log row in `Planning/PROGRESS.md` quoting the owner's words above.
5. **Check:**
   - `uv run pytest -q tests/unit/test_repo_docs.py` (it guards CLAUDE.md and Project.md structure);
   - then the full `uv run pytest -q` and `make check` (Rule 6A.4: `main` must never be red).
6. **Commit and merge:** commit `planning: model roles (orchestrator, executor, auditor)` on the branch with the Rule 6A checks, fast-forward `main`, and re-run `uv run pytest -q` and `make check` on `main`.
7. **Push and check CI:** `git push origin main claude/model-roles`, confirm level with `git status -sb`, and check CI success on the full SHA. Leave the checkout on `main`.
8. **Report to the owner:**
   - the new rule in plain words;
   - how the next stage (41) will select models;
   - any interpretation made ("Extra" → xhigh);
   - any limitation (for example, the orchestrator chat must be started as Opus 5.5 xhigh by the owner or set with the session tools).

## Open problems / decisions owed
- Owed to the owner, only if the docs leave it unclear: the meaning of "Opus 5.5 Extra".

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 uv run …`.
- Commits: `PRE_COMMIT_HOME=$TMPDIR/pre-commit`. The hooks skip `Project.md` and `Planning/`; add `SKIP=end-of-file-fixer` only if `.claude/settings.json` is staged.
- Push with `allowed_domains: github.com`. CI: `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>` with `allowed_domains: api.github.com`; wait in a background until-loop.
- `make check` and the serial pytest take several minutes each: run them in the background and grep `passed|failed` (nanobind "leaked" warnings come last).

## Files to read first
`Project.md` (all, especially Rules 1, 6, 6A, 7, 8 and the checklist), `Planning/PROGRESS.md`, this file, `Planning/02-stage-protocol.md`, `CLAUDE.md`, `tests/unit/test_repo_docs.py`.

## Not yet verified (all of it — nothing was done)
Everything in "Next steps".
