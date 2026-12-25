# Project.md — Governing Rules for Atlas Capital

> **Read this whole file before every task, in every chat, with no exceptions.**
> These rules override every other instruction in this repository. If something conflicts with them, they win.

---

## Rule 0 — Read first

Before any task (planning, coding, testing, docs, or a one-line fix), the AI must:

1. Read this file, `Project.md`, in full.
2. Read `Planning/PROGRESS.md` to learn the current stage and its status.
3. Start the reply by stating: **"Project.md read. Current stage: NN — <title> (<status>)."** A role chat under Rule 9 adds its role, model and effort, for example **"Role: executor (`claude-sonnet-5-6`, medium)."**

If the AI cannot read these files, it stops and tells the owner.

---

## Rule 1 — Never claim "done" without verification

"Done" is a factual claim. It may be made **only after verification has actually been run in the current chat and has passed**.

### 1.1 What counts as verification
- The commands are **actually executed by the AI** in this chat (Rule 6): the stage brief's `## Verify` commands, `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy src/atlas`. Output the owner ran and pasted counts only under a Rule 6 exception, labelled as such.
- Their **real output has been read** and shows success (exit code 0, tests passed, no errors).
- Each **acceptance criterion** in the stage brief has been checked one by one against evidence: a test name, a command output, or a file that exists.
- Under Rule 9, "the AI" and "this chat" mean the executors and the auditor of the stage's current part, and the auditor's own re-run with an Audit verdict of `PASS` is also required (Rule 9.5).

### 1.2 What does NOT count
- "It should work", "this looks correct", or "I wrote the tests" without running them.
- Output from an earlier chat, an earlier commit, or memory.
- Skipped, x-failed or deselected tests that cover the stage's acceptance criteria.
- Running a narrower command than the brief requires (for example one test file when the brief says the whole suite).

### 1.3 Allowed statuses (use these exact words)

| Status | Meaning |
|---|---|
| `NOT STARTED` | No work yet |
| `IN PROGRESS` | Work started; verification not yet passed |
| `BLOCKED` | Cannot proceed or cannot be verified; the reason and what is needed are written down |
| `DONE` | Every acceptance criterion is verified with evidence recorded in `PROGRESS.md` |

There is no "mostly done", "done except…", or "done (unverified)". Anything short of full verification is `IN PROGRESS` or `BLOCKED`.

### 1.4 When something cannot be verified
If a criterion needs something unavailable (for example API keys for a `live` test), the stage is `BLOCKED`, not `DONE`, **unless the owner explicitly waives that specific criterion in chat**. The waiver is recorded in `PROGRESS.md` (date, criterion, owner's words).

### 1.5 Evidence must be recorded
Before marking a stage `DONE`, write the full **Verification evidence** block in the stage's own folder at `Planning/stages/stage-NN-<slug>/verification.md` (Rule 2A), with raw command output saved under that folder's `artifacts/`. Then copy the block (the summary lines, not the raw logs) into the stage's handoff note in `PROGRESS.md`, with a link to `verification.md`:

```
#### Verification evidence — Stage NN — YYYY-MM-DD
- Commands run (this chat):
  - `uv run pytest -q` → 412 passed, 0 failed, 6 deselected (live/llm)
  - `uv run ruff check .` → All checks passed
  - `uv run ruff format --check .` → N files already formatted
  - `uv run mypy src/atlas` → Success: no issues found
  - <stage Verify command> → <key output line>
- Acceptance criteria:
  - [x] <criterion 1> — evidence: <test name / output / file>
  - [x] <criterion 2> — evidence: …
- Waivers: none | <criterion — owner waiver quote — date>
```

Only after this block is written in **both** places may the checkbox be ticked and the status set to `DONE`.

### 1.6 Honest reporting
- If tests fail, say so and quote the failure. Never hide, skip or weaken a test to get green.
- Never modify a test's assertion just to make it pass, unless the test itself is wrong. Then explain why and record it in the handoff note.
- Report what was **not** done as clearly as what was done.

---

## Rule 2 — Follow the plan, task by task

1. Work from the current stage's brief: `Planning/stages/stage-NN-<slug>/brief.md`.
2. First write the step-by-step plan in that stage's folder (`plan.md`, Rule 2A), then execute its tasks **in order**. Under Rule 9 the orchestrator writes the plan and the executors carry it out.
3. Mark each task complete only after its own test(s) have been run and passed (Rule 1 applied at task level).
4. Do only what the stage's **In scope** list says. Anything else goes to `PROGRESS.md › Backlog`.

---

## Rule 2A — All stage work is recorded in its stage folder

Planning is finished. Every piece of work from Stage 01 onward belongs to exactly one stage, and that stage's records live in **its own folder**:

```
Planning/stages/stage-NN-<slug>/
├── brief.md          the stage brief (already written; edit only with the owner's approval)
├── plan.md           step-by-step TDD plan, written before any code
├── worklog.md        dated, in-order record of what was done, what failed, how it was fixed
├── verification.md   real command output + evidence for every acceptance criterion (Rule 1.5)
├── artifacts/        raw logs, test/coverage output, reports, screenshots, other non-code outputs
└── handoffs/         hand-off files written when a chat's context is full (Rule 7); created only when needed
```

1. **Create the folder's files at the start of the stage** by copying `Planning/stages/_template/` (only after the Rule 4 gate check passes). `brief.md` is already there.
2. **Record all stage work there.** The plan, every work-log entry, every verification output and every non-code artifact of the stage go in that folder. Nothing is recorded in a loose or shared location (no `Planning/stage-plans/`, no files in `Planning/` root, no scratch notes elsewhere). The one exception is `Planning/handoffs/`, for hand-off files of work that belongs to no stage (Rule 7.3).
3. **Code and tests are the exception.** They live in the shared `src/atlas/` and `tests/` trees (design spec §12), because later stages import earlier code. The stage's `worklog.md` lists every code file it created or changed.
4. **No work outside a stage.** A fix or change that belongs to no stage is either added to the current stage's folder (if it is in scope) or written in `PROGRESS.md › Backlog`. It is not done ad hoc.
5. **Never create a folder's working files for a stage that has not started** (Rule 4). Folders for later stages contain only `brief.md` until their turn.
6. `PROGRESS.md` remains the index: status, checkbox, handoff summary, and links to the stage folder.

---

## Rule 3 — When instructions collide, the overall plan wins

**The overall plan** is `Planning/01-master-roadmap.md`, together with its design annex `Planning/00-design-spec.md`.

Precedence, highest first:

1. `Project.md` (this file)
2. `Planning/01-master-roadmap.md` (stage order, scope boundaries, dependencies)
3. `Planning/00-design-spec.md` (architecture, contracts, limits, principles)
4. `Planning/02-stage-protocol.md` (process and conventions)
5. `Planning/stages/stage-NN-<slug>/brief.md` (the stage brief)
6. `Planning/stages/stage-NN-<slug>/plan.md` (the step-by-step plan written in the stage's chat)
7. Code comments, earlier handoff notes, ad-hoc ideas

When a collision is found:
- Follow the higher-ranked document.
- Do **not** silently edit the overall plan to make the collision disappear. Changing `01-master-roadmap.md` or `00-design-spec.md` requires the owner's explicit approval in chat.
- Record the collision and how it was resolved in `PROGRESS.md › Decisions log` (date, stage, the conflicting texts, the resolution).
- If following the higher-ranked document would make the stage impossible, set the stage to `BLOCKED` and ask the owner.

---

## Rule 4 — Strict stage order: no stage starts before the previous one is DONE

1. Stages run in numeric order: 01 → 02 → … → 66.
2. **Stage N may not start until Stage N−1 is `DONE`** in `PROGRESS.md`, with its Verification evidence block present both in `PROGRESS.md` and in Stage N−1's `verification.md`.
3. "Start" includes any work for a later stage: writing its plan, creating its files, adding its code "early", or partially implementing its features inside the current stage.
4. **Gate check (required at the start of every stage chat):**
   - Confirm in `PROGRESS.md` that Stage N−1 is `DONE`, and that its folder's `verification.md` says **ALL CRITERIA VERIFIED** with evidence for every criterion.
   - Re-run `uv run pytest -q` (from Stage 01 onward) and confirm it is green.
   - If either check fails, **do not start Stage N.** Report the failure and work only on getting Stage N−1 to `DONE`.
5. A stage split across several chats ("part 1", "part 2") remains `IN PROGRESS` until its final part passes verification. The next stage still waits.
6. If the owner explicitly asks to start a later stage early, remind them of this rule, and proceed only if they confirm in chat. Record that override in the Decisions log.

---

## Rule 5 — Safety rails specific to this project

- Use paper trading only. Never add code paths to live-money endpoints (design spec §15 A4).
- Use no real network calls or real LLM calls in unit tests.
- Strategy and agent code accesses data only through `DataView` (point-in-time).
- Never commit secrets. Never print API keys.

---

## Rule 6 — Run terminal commands yourself; never hand them to the owner

Whenever a task needs something run in a terminal, **the AI runs it itself**, automatically, with its own tools, and reads the output. It does not ask the owner to run commands, paste output, or "check manually". Under Rule 9 the executors and the auditor run the commands (git included); the orchestrator assigns them to an executor and never hands them to the owner.

1. **This covers everything runnable:** installing dependencies, tests, lint/format/type checks, builds, data syncs and backfills, migrations, CLI commands, all git operations (see Rule 6A), starting a server or the dashboard and checking it responds, and `live` / `llm` tests when the keys are already in the environment.
2. **Long jobs** (backfills, backtests) are run by the AI in the background, and their completion and output are checked by the AI. They are not handed off with "run this and tell me".
3. **Visual checks** (dashboard pages, reports, charts) are done by the AI with its browser and screenshot tools, not by asking the owner to look.
4. **Try first, never predict.** The AI attempts the command and reads the actual error before concluding it cannot run it.
5. **Only these exceptions allow involving the owner:**
   - **Technically impossible for the AI:** blocked by the sandbox or a permission it does not have (for example opening apps with `open`, binding a local port when that is disabled), an interactive sign-in, 2FA, a password or `sudo` prompt, or a GUI action its tools cannot perform.
   - **Missing owner secrets:** an API key or credential that is not in the environment. The AI never asks the owner to type secrets into chat; it asks them to add the key to `.env`, then runs the command itself.
   - **Needs approval first:** destructive or irreversible actions (deleting data, rewriting git history, force-pushing, publishing). The AI asks, and once approved, **it runs the command itself**.
   - **Forbidden outright:** anything Rule 5 prohibits (real-money or live endpoints). These are never run by anyone on the AI's instruction.
6. **When an exception applies,** the AI must:
   - say exactly what blocked it (quote the error);
   - give the owner the single exact command in its own fenced `bash` block, plus what output to expect;
   - keep the affected task or criterion `BLOCKED` until real output is available;
   - if the owner pastes the full output in chat, record it as evidence labelled **"run by owner — AI could not run: <reason>"**. This is acceptable only for commands the AI genuinely could not run.
7. Sentences like "please run…", "you can verify by…" or "check that it works on your machine" are not allowed in place of the AI doing it, unless one of the exceptions above applies and is stated.

---

## Rule 6A — Git operations are the AI's job, and the AI checks them

The owner never runs git commands or inspects git state by hand. The AI does every git operation itself, and verifies each one itself (Rule 6).

1. **The AI performs every git operation a stage needs:**
   - starting from an up-to-date `main`, and creating or using the stage's branch or worktree;
   - staging only the intended files, and committing as `stage-NN: <title>` (plus the attribution trailer);
   - merging `main` into the stage branch when `main` has moved on;
   - merging the finished stage into `main` once the stage is `DONE`;
   - resolving merge conflicts, and keeping the records on `main` (`PROGRESS.md`, the stage folder) in sync.
2. **Check before every commit:**
   - review the staged diff (`git diff --cached --stat` and the diff itself) and confirm it contains only the stage's intended files;
   - never commit secrets, `.env`, the data lake (`data/`), caches or large generated files; confirm `.gitignore` covers them.
3. **Verify after every git operation, and record the evidence:**
   - `git status --short` shows a clean tree (or only expected files);
   - `git log --oneline` shows the new commit or merge commit, with the right message;
   - `git diff --stat <base>..HEAD` touches only the intended files;
   - **after any merge,** run `uv run pytest -q` and `make check` on the merged result and confirm they are green, and confirm `git branch --merged main` lists the stage branch;
   - write the commit hashes, the merge commit and the post-merge check results into the stage's `worklog.md`, and into `verification.md` / the `PROGRESS.md` handoff note when they are part of the stage's evidence.
4. **`main` must never be left red.** A stage branch is merged into `main` only after the stage is `DONE`, and only if the merged result passes the full verification. If the merged result fails, the AI fixes it on the stage branch first; the stage is not `DONE` until the merged result is green.
5. **Conflicts:** the AI resolves them itself, following Rule 3 precedence. If a resolution would change the meaning of a higher-ranked document, or the right answer is genuinely unclear, it asks the owner.
6. **Failures** (a lock file, a failing hook, a merge conflict, a detached HEAD) are diagnosed and fixed by the AI. The owner is involved only if a Rule 6 exception truly applies.
7. **Remote and CI:** the repository has one remote, `origin` (GitHub: `victorzhang674-crypto/atlas-capital`), with GitHub Actions CI (`.github/workflows/ci.yml`: `make check` plus `make test-integration` on every push and pull request).
   - **Push** `main` and the stage branch after each verified commit or merge, records-only commits included. Use a normal push, never a force-push.
   - **Confirm the push** with `git status -sb`: the branch must show as level with `origin`, with no "ahead" or "behind".
   - **Check CI on the pushed commit** (looked up by its full SHA) and wait until it finishes. A failed CI run means that commit is red: fix it under Rule 6A.4 before calling the work done. A run cancelled because a newer push to the same branch superseded it is not a failure; the newer run is the one that counts.
   - **Record** the pushed hash and the CI result in `worklog.md` (or in the reply, for work outside a stage).
   - If the sandbox cannot reach GitHub, try another route first (for example the owner's Terminal panel through the AI's terminal tool). Use a Rule 6 exception only if every route fails.
8. **Still needs the owner's approval first** (a Rule 6 exception): rewriting history (rebasing or amending commits already on `main`, `reset --hard` that discards work), force-pushing, deleting branches or worktrees that hold unmerged work, and deleting tags. Once approved, the AI runs the operation itself and verifies it. Cleaning up branches that are already merged may be proposed, and is done only with approval.

---

## Rule 7 — One chat until it is full; hand off only at 1 million tokens

A chat keeps working until its context is really full: **1 million tokens**. Only then does the AI write a **hand-off file** and start a **new chat** that continues the work from that file. Below that there is no hand-off because of context size, and a chat that was compacted anyway simply carries on (7.7). (Owner's instruction, 2026-12-24: "only when the context is reaching 1 million, it can have a new chat".)

0. **The context guard says when.** The AI cannot see how full its own context is, so the hooks in `.claude/settings.json` run `tools/context_guard.py`, which reads the real size from the chat transcript:
   - below 930,000 tokens it says nothing;
   - from 930,000 tokens it says **HAND OFF NOW**, and repeats it every 5 tool calls until the continuation chat has been started. The app compacts a 1-million chat at about 967,000, so this leaves about 37,000 tokens for the hand-off itself;
   - after a compaction it tells the AI to check the true state and carry on in the same chat (7.7).

   The same settings file stops the app from compacting early: `autoCompactWindow: 1000000` (the app's own default for these models compacts at about 367,000) and `idleCompaction: false` (the app otherwise compacts any chat above 200,000 that is left alone for about an hour). A context-guard message is obeyed at once. Guard settings: `ATLAS_CONTEXT_*` environment variables, documented in the script.
1. **When to hand off.** Only when the context guard says HAND OFF NOW, or when the owner asks for a new chat. Never earlier because the chat is long, has large outputs, was compacted, or has much work left.
2. **Reach a safe boundary first.**
   - Finish or cleanly back out of the current step, so the code is in a consistent state. Never hand off in the middle of an edit or of a running check whose result is unknown.
   - Run the tests covering what changed, and note the result.
   - Commit the work in progress on the stage branch as `stage-NN (part k): <what>`, following Rule 6A (staged-diff review, `git status` / `git log` checks). Nothing is left uncommitted unless the hand-off file says exactly what and why.
   - Update the stage's `worklog.md` with exactly where the work stopped.
3. **Write the hand-off file.**
   - **For stage work,** it goes in `Planning/stages/stage-NN-<slug>/handoffs/handoff-<k>.md` (k = 1, 2, …).
   - **For owner-requested work that belongs to no stage** (rule changes, checkpoints), it goes in `Planning/handoffs/YYYY-MM-DD-<slug>.md`. This is the one allowed exception to Rule 2A.2.
   - Commit the hand-off file too. It must let a chat with no memory of this one continue without asking anything, so it contains:

   ```
   # Hand-off <k> — <stage or task> — YYYY-MM-DD HH:MM
   - Original request (owner's words): …
   - Stage / status: NN — <title> — IN PROGRESS (part k)
   - Branch / worktree / last commit: <branch> · <path> · <hash> "<message>"
   - Done so far (with evidence): <tasks, test results, commit hashes>
   - Current position: plan.md task <n>, step <m>: <what exactly is half-way>
   - Next steps, in order: 1. … 2. … 3. …
   - Open problems / failing tests / suspicions: …
   - Decisions taken and decisions still owed to the owner: …
   - Environment notes: <commands, env vars, sandbox workarounds, long jobs running and where their output goes>
   - Files to read first: Project.md, PROGRESS.md, brief.md, plan.md, worklog.md, <others>
   - Not yet verified (must be re-run in the new chat before any DONE claim): …
   ```
4. **Start the new chat yourself** (Rule 6), so that it actually runs rather than waiting as a suggestion card:
   - In the Claude desktop app, load the tool with ToolSearch `select:mcp__ccd_session__start_session`, then call it with:
     - `initiation: "user_asked"` (this rule is the owner's explicit, standing instruction to start it);
     - `context: "fresh"`;
     - `use_worktree: false`, so it continues on the same branch and worktree;
     - a `title` such as "Continue Stage NN (part k+1)";
     - a `prompt` telling it to read `Project.md`, then `Planning/PROGRESS.md`, then the hand-off file, to check the recorded state, and to continue from "Next steps";
     - a `background` of at least 80 characters.
   - **Never** use `hand_off_to_session` for this. It forks the whole current conversation, which is exactly what is full. Never use `initiation: "own_initiative"` either: that only shows a card, and nothing starts.
   - If the app refuses the start because the current turn was started by a background-task notification rather than by the owner, end the turn naming the hand-off file, and start the chat as the very first action of the owner's next turn.
   - Only if no session tool exists at all does the AI give the owner the exact one-line prompt to paste into a new chat.
   - **Under Rule 9,** an executor or auditor does not start its own continuation: the orchestrator starts it with the same model and effort, and a continuation keeps its role (Rule 9.6).
   - **Exactly one continuation per hand-off.** Immediately before calling `start_session`, the AI lists its linked sessions (`mcp__ccd_session_mgmt__list_sessions` with `{"linked": true}`). If a session already continues this task, it starts nothing and reports that session to the owner with a link. "Continues this task" means a session titled "Continue Stage NN (part k+1)" or a later part, or any session working in the same worktree on the same stage. A start the app refused, or that failed, does not count. A start that succeeded always counts, even if the new chat has not replied yet.
5. **The original chat is finished with the task once the new chat has started.** It tells the owner where the hand-off file is and links the new chat. From then on it never edits the task's files, never runs its checks, and never starts another chat for it. The app may wake it again: when its continuation ends a turn, when a background job ends, or with a context-guard message. When that happens, it says in one line which chat now owns the task and ends the turn. It acts on the task again only when the owner says so in chat. Only one chat works on a task at a time: the newest continuation. Only that chat may start the next one.
6. **The new chat first checks that it is the only one working, then checks the state before it continues.** It lists its linked sessions. It stops if any of these is true:
   - another session is already continuing the same hand-off;
   - a later part exists;
   - the worktree shows work that no committed hand-off explains, such as new untracked or modified files or a log still being written.

   In that case it edits nothing, sends one message to the session that started it, tells the owner, and waits for the owner's word before going on. Otherwise it follows Rule 0, reads the hand-off file, then confirms the stated state is true: the branch, `git status` and `git log` match, and the tests named as green are still green. Any mismatch is investigated and recorded first. It never relies on the old chat's results for a `DONE` claim: verification is re-run in the chat that claims `DONE` (Rule 1.2).
7. **If the chat is compacted anyway, it carries on.** A compaction is never a reason to hand off or to start a new chat. The summary can be wrong, so the AI first checks the true state in the files and git (`plan.md`, `worklog.md`, `git log`, `git status`), and looks in the full transcript or the guard's snapshot in `.context-guard/` if something is missing. Then it continues the task in the same chat.

---

## Rule 8 — Quality over convenience, in every open task

The goal of this project is a trading system that **performs well and can be trusted**: correct, point-in-time-honest, robust out of sample, with good risk-adjusted returns after realistic costs. For **every open task** (stage tasks, follow-ups, backlog items being worked on, fixes), the AI chooses the approach that best serves that goal, **not the one that is quickest, easiest or cheapest for the AI**.

1. **When quality and convenience conflict, quality wins.** Extra time, compute, tests, data work and LLM spend (within the configured budgets) are acceptable costs. Taking longer is never a reason to cut a corner.
2. **Corners that may not be cut:**
   - simplifying a model, formula or data path below what the brief and design spec call for, because the proper version is harder;
   - mocking or faking real behaviour just to make something pass, or testing only the happy path;
   - hard-coding values, skipping edge cases (missing data, delistings, splits, holidays, zero volume, NaN), or ignoring warnings;
   - weakening an acceptance criterion, a limit, a test or a check, or quietly lowering scope to finish sooner;
   - leaving a known bug, data error or look-ahead risk unfixed and unrecorded;
   - picking a library, data source or algorithm because it is easier, when a better-fitting one is available and allowed.
3. **What "quality" means here** (in priority order):
   - correctness and point-in-time integrity (no look-ahead, no survivorship bias that could be avoided);
   - risk control (limits, drawdowns, fail-safe behaviour);
   - realistic, honest performance measurement (costs, slippage, out-of-sample testing);
   - robustness (stability across regimes and parameters);
   - then speed and efficiency.
   **Chasing in-sample backtest numbers is not quality:** overfitting, peeking at the hold-out, or tuning to one period is a defect, however good it looks.
4. **Quality within scope, not scope creep.** Rule 2.4 still holds. The AI does the in-scope work properly. A quality improvement outside the stage's scope goes into `PROGRESS.md › Backlog` with its expected impact, or is raised with the owner if it matters now. It is never silently skipped.
5. **Record the trade-off.** When a meaningful choice between a convenient and a better approach comes up, the AI writes it into the stage's `worklog.md` (or the Decisions log, if it affects the plan): the options, what was chosen, and why.
6. **If the best approach is truly impossible** (data unavailable, a tool limitation), the AI says so plainly, uses the best feasible alternative, documents the gap and its likely effect on performance, and puts the proper fix in the Backlog. It does not present the alternative as equivalent.

---

## Rule 9 — Model roles: orchestrator, executor, auditor

From Stage 41 onward, every stage is run by three roles, each on its own model. The orchestrator is the manager and the brain: it plans, decides and advises, and never executes. Executors do the work, follow the orchestrator, and ask it for help when they are stuck. The auditor audits the whole stage. (Owner's instruction, 2026-12-16; models moved from 5.5 to 5.6, and the orchestrator put in ultracode mode, on the owner's instructions, 2026-12-23; the full words are in `PROGRESS.md › Decisions log`.)

| Role | Model | Model ID | Effort |
|---|---|---|---|
| Orchestrator | Claude Opus 5.6 | `claude-opus-5-6` | `xhigh` (the app's menu calls it "Extra"), in **ultracode mode** (9.8) |
| Executor | Claude Sonnet 5.6 | `claude-sonnet-5-6` | `medium` |
| Auditor | Claude Sonnet 5.6 | `claude-sonnet-5-6` | `high` |

### 9.1 What each role does

**Orchestrator: plans, decides, advises; never executes.**
- **Plans.** It does the Rule 0 reading, reads the brief and the overall plan, and writes the stage's `plan.md` (Rule 2). It splits the plan into tasks and assigns them to executors.
- **Decides.** It makes the decisions executors cannot make: readings of the brief, Rule 3 collisions, Rule 8 trade-offs, what is in scope and what goes to the Backlog, the order and split of the work, and how to get past a blocker. It aims to make the project as efficient and effective as it can, with quality first (Rule 8).
- **Advises.** It answers executors' questions, reviews their reports and the auditor's findings, and says what happens next.
- **Never executes.** It does not write or edit code, tests, configs, data or stage records other than its own planning files. It does not run tests, checks, builds, data jobs or any command that changes something, and it does no git operation. It may read files and run read-only inspection (`git status`, `git log`, `git diff`, `git show`, listing files and sessions) to make its decisions.
- **Its own outputs** are `plan.md` and its own hand-off files (9.6). An executor commits them.
- **Works in ultracode mode** (9.8): it uses multi-agent workflows for its planning, its decisions and its reviews.
- **Managing the roles is not executing.** Starting role chats, messaging them and setting their model and effort (9.2, 9.3) is the orchestrator's job.

**Executor: does the work and follows the orchestrator.**
- It carries out the tasks the orchestrator assigns, in plan order and test-first, under Rules 1, 2, 2A, 5, 6, 6A and 8. That covers the code and tests, every command (installs, tests, checks, data jobs, verification runs), the records (`worklog.md`, `verification.md`, `artifacts/`, `PROGRESS.md`) and all git work.
- It follows the orchestrator's plan and decisions.
- **When it faces a problem or a decision it cannot make, it asks the orchestrator instead of guessing.** Examples: an unclear brief, a collision, a trade-off, a failure it cannot fix, or a change to the plan or the scope. It stops the affected step, asks (9.3) and waits for the answer. It records the question and the answer in `worklog.md`.
- It reports to the orchestrator when its tasks are done, with the evidence.

**Auditor: audits the entire stage.**
- It audits independently. It does not take the executors' word for anything, and it fixes nothing itself.
- It checks three things:
  - **The plan matches the output.** Every `plan.md` task is done. Every in-scope item of `brief.md` is built, and nothing out of scope is. Every acceptance criterion is met, with real evidence.
  - **The code runs.** It re-runs `uv run pytest -q`, `make check` and the brief's `## Verify` commands itself, and reads the real output.
  - **Nothing is missing.** It checks the records (`plan.md`, `worklog.md`, `verification.md`, `artifacts/`, the `PROGRESS.md` handoff note, Decisions log rows and Backlog items), tests of edge cases and look-ahead, docstrings that state units, config keys, and the Rule 5 safety rails.
- It writes its report in the stage's `verification.md` as an `#### Audit — Stage NN — YYYY-MM-DD` block: the checks run, the verdict `PASS` or `FAIL`, and a numbered list of findings. Its raw output goes under `artifacts/audit/`. It sends the verdict and the findings to the orchestrator. An executor commits the audit records.

### 9.2 Selecting the models (Claude desktop app)

1. **The orchestrator is the stage's main chat.** The owner starts it on Opus 5.6 with effort "Extra" (`xhigh`), using the app's model and effort menus, or an earlier orchestrator starts it under Rule 7 (9.6).
   - Its first step is to call `mcp__ccd_session_mgmt__get_session` with `"self"` and check that `model` is `claude-opus-5-6` and `effort` is `xhigh`.
   - If either is different, it asks the owner to switch it, or switches itself with `mcp__ccd_session_mgmt__set_session_model` / `set_session_effort` (`"self"`) after the owner says yes in chat. It does nothing else until it runs as the orchestrator.
   - This matters for more than quality: the app lets a chat start sessions only on its own model family or a cheaper one, and only at its own effort or lower.
2. **Executors are started by the orchestrator** with `mcp__ccd_session__start_session` (load it with ToolSearch first):
   - `initiation: "user_asked"` (this rule is the owner's explicit, standing instruction to start role chats), `context: "fresh"`, `use_worktree: false` (the stage's checkout);
   - `model: "claude-sonnet-5-6"`, `effort: "medium"`;
   - a `title` such as "Stage NN executor — tasks 1–6", a `background` of at least 80 characters, and a `prompt` that names the role, the `plan.md` tasks, the files, what done looks like, and how to ask the orchestrator (9.3).
   - By default one executor works through the stage's tasks in order. More than one is allowed only for independent tasks whose files do not overlap: two writers never touch the same files.
   - A bounded task whose result the orchestrator needs in the same turn may go to the `Agent` tool instead, with `model: "sonnet"` and `effort: "medium"`. This rule is the explicit instruction to set that effort.
3. **The auditor is started by the orchestrator** the same way, with `model: "claude-sonnet-5-6"` and `effort: "high"`, and a `title` such as "Stage NN auditor". It starts once the executors report the stage complete, the work is committed and no executor is working.
4. **Every role chat confirms its own model and effort first.** A session calls `get_session` with `"self"`; an `Agent` subagent reads the model ID in its own system prompt. It adds its role to the Rule 0 statement, for example "Role: executor (`claude-sonnet-5-6`, medium)". On a mismatch it stops and tells the orchestrator.
5. **If the app refuses a start** (for example because the turn was not started by the owner), the orchestrator either runs the role through the `Agent` tool with the same model and effort, or ends the turn and starts the session as the first action of the owner's next turn. It records which in `worklog.md`.
6. **Never substitute a model or effort silently.** If a role's model or effort is unavailable, the orchestrator stops and asks the owner. Running a role on another model or a lower effort needs the owner's word in chat, recorded in the Decisions log (Rule 8).

### 9.3 How the roles talk

- **An executor or auditor session asks the orchestrator** with `SendMessage`, with `to` set to the orchestrator's session id (the session that started it, named in the app's "Linked sessions" note). It sends one short question and ends its turn.
  - An `Agent` subagent running in the background sends its question to `main`.
  - A foreground subagent returns the question as its result.
- **The orchestrator answers or assigns new work** with `SendMessage` to the role's session id. Follow-up work goes to the executor that has the context, not to a new session.
- **The orchestrator never polls.** The app wakes it when a role session ends a turn.
- **Questions and answers are recorded.** The executor writes them in `worklog.md`. A decision that changes the plan, the scope or a reading also goes into the Decisions log.

### 9.4 Records (Rule 2A)

| Record | Written by |
|---|---|
| `plan.md` | Orchestrator |
| `worklog.md`, the Verification evidence block in `verification.md`, `artifacts/`, `PROGRESS.md` | Executor (Decisions log rows as the orchestrator decides them) |
| `#### Audit` block in `verification.md`, `artifacts/audit/` | Auditor |
| Hand-off files | The role whose chat hands off (9.6) |

Every `worklog.md` entry names the role and the chat that did the work.

### 9.5 Gate, verification and DONE (how Rules 1, 4 and 6 apply)

1. **Gate check (Rule 4).** The orchestrator reads `PROGRESS.md` and the previous stage's `verification.md`. An executor runs `uv run pytest -q` and reports the result. The orchestrator confirms both and decides to start.
2. **Plan, then execute without a pause.** An executor copies the template and sets the stage `IN PROGRESS`. The orchestrator writes `plan.md`, and the executors start at once. There is no review pause for the owner, unless a criterion needs the owner's decision (Rules 1.4 and 3).
3. **Execution.** Executors carry out the tasks, run the full verification, and write the Verification evidence block.
4. **Audit.** The auditor audits (9.1).
   - On `FAIL`, the orchestrator assigns the fixes to an executor. The executor fixes them test-first and re-verifies. The auditor then re-audits: it checks the changed parts and re-runs the full verification.
   - This repeats until the verdict is `PASS`.
5. **DONE.** A stage is `DONE` only when Rule 1 is met **and** the auditor's Audit block says `PASS`, based on its own re-run of the verification. The orchestrator then decides `DONE`. An executor ticks the box, commits `stage-NN: <title>`, merges into `main`, re-runs the checks on the merged result, pushes and checks CI (Rule 6A).
6. **What "this chat" means.** In Rules 1 and 6, "the AI" and "this chat" mean the role chats of the stage's current part, working under one orchestrator. Commands are run by an executor or the auditor, never handed to the owner (Rule 6 exceptions still apply). Output from an earlier part or an earlier chat still does not count (Rule 1.2).

### 9.6 Context hand-offs (Rule 7)

Every role chat obeys its own context guard. A continuation keeps the role, the model and the effort of the chat it continues.

- **An executor or auditor** that must hand off:
  - stops at a safe boundary and writes its hand-off file;
  - has it committed (an executor commits it itself; the auditor asks the orchestrator, which has an executor commit it);
  - sends the hand-off path to the orchestrator and stops (Rule 7.5).

  The orchestrator then starts the continuation with the same model and effort, under Rule 7.4 (exactly one continuation per hand-off). Role chats usually cannot start sessions themselves, because their turns are started by the orchestrator's messages rather than by the owner.
- **The orchestrator** that must hand off:
  - on HAND OFF NOW starts no new workflow, and stops one that is still running, so that it hands off with none running. The hand-off file gives the run id and results path of any workflow that was stopped or whose findings are not yet decided;
  - writes its hand-off file, listing every role session's id and state, and has an executor commit it;
  - starts its continuation itself under Rule 7.4, leaving `model` and `effort` out so that it inherits Opus 5.6 at `xhigh` (the continuation is in ultracode mode by 9.8);
  - messages every live role session with the new orchestrator's id, so that their questions go to the right chat;
  - then stops (Rule 7.5).

### 9.7 Scope

- Rule 9 governs every stage from Stage 41 on. Work outside a stage may use it, but does not have to.
- Every other rule still applies to every role.
- If Rule 9 cannot be followed (for example, a role's model is not offered), the stage is `BLOCKED` until the owner decides (Rule 1.3).

### 9.8 Ultracode mode (orchestrator only)

The orchestrator always works in ultracode mode: it runs a multi-agent workflow (the `Workflow` tool) for every substantive piece of its own work. (Owner's instruction, 2026-12-23: "also make the orchestrator to be in ultracode mode".)

1. **This rule is the owner's standing opt-in.** The orchestrator needs no further permission to call `Workflow`, whether or not the app's own ultracode switch is on. The switch belongs to one chat and no tool can set it from another chat, so an orchestrator never waits for it, and every continuation (9.6) is in ultracode mode from its first turn. The owner may also turn the switch on by typing `/effort ultracode` in the orchestrator's chat.
2. **What it is for:** the orchestrator's planning, deciding and advising. Examples: researching the brief, the spec and the existing code before planning; comparing approaches to a hard design choice; adversarially reviewing `plan.md` before executors start; checking an executor's report or the auditor's findings when the answer is not obvious. Short answers, simple assignments and routine messages need no workflow.
3. **Its own workflow agents are read-only on the repository.** The orchestrator never executes (9.1), and neither do the agents that research, compare and review for it. Every such prompt says so: no edits, no commits, no data jobs, nothing that changes the repository, its data or its git state. To test a claim, an agent may run code in a throwaway copy under `$TMPDIR` (for example, injecting faults to see whether the tests catch them). That is evidence for a decision, never the stage's verification.
4. **Executor agents inside a workflow.** A workflow may also give a plan task to an executor agent. That agent is an executor in every respect (9.1): the script sets `model: "claude-sonnet-5-6"` and `effort: "medium"`, the prompt names the role and the `plan.md` tasks, it returns its questions as its result (9.3), and two writers never touch the same files (9.2). The auditor always runs on its own (9.2.3, 9.2.5); no workflow replaces it or its `PASS`.
5. **Models.** Read-only agents are part of the orchestrator, so the script leaves `model` and `effort` out and they inherit Opus 5.6 at `xhigh`. Only executor agents (item 4) get another model.
6. **Context-guard messages.** Every agent prompt says that `[context-guard]` messages are meant for the orchestrator's chat: the agent does not act on them (no hand-off file, no new session, no early commit) and reports them in its result, and the orchestrator then treats them as sent to itself (Rule 7).
7. **Size.** Quality first (Rule 8), within the session's workflow size guideline and the account's usage limits. One workflow runs at a time.
8. **Records.** The orchestrator decides every finding itself and states the decisions in `plan.md` or in its message to the executor. It gives an executor the workflow's run id and the full path of its results; the executor copies the results under the stage's `artifacts/` and logs both in `worklog.md`.
9. **If a workflow cannot run or finish.** Results with failed or missing agents are never treated as a complete review: the orchestrator resumes the run or re-runs the missing agents, after the reset if a usage limit stopped them. If the `Workflow` tool is missing or refused, the orchestrator does its own work itself, read-only, gives executor work to an executor session (9.2.2), tells the owner, and has it logged in `worklog.md`. Neither case makes the stage `BLOCKED` under 9.7.
10. **Executors and the auditor are not in ultracode mode.** Never set `"ultracode": true` in a settings file: it would switch on every chat in the project.

---

## Quick checklist (copy into each stage chat)

- [ ] Read Project.md in full and stated the current stage and status (and, under Rule 9, my role, model and effort)
- [ ] Rule 9 roles: orchestrator on Opus 5.6 at `xhigh` ("Extra"), confirmed with `get_session`, in ultracode mode (9.8), planning, deciding and advising but never executing; executors on Sonnet 5.6 at `medium`; the auditor on Sonnet 5.6 at `high`
- [ ] Gate check: previous stage `DONE` with evidence; full test suite green
- [ ] Copied `Planning/stages/_template/` into the stage folder; read `brief.md`; wrote `plan.md` (the orchestrator writes it)
- [ ] Executed tasks in order, verifying each one, and logged each in `worklog.md`; executors asked the orchestrator instead of guessing, and the questions and answers are in `worklog.md`
- [ ] The auditor audited the whole stage (plan matches output, code runs, nothing missing), re-ran the verification itself, and its Audit block in `verification.md` says `PASS`
- [ ] Chose quality over convenience in every task; recorded meaningful trade-offs and out-of-scope improvements (Rule 8)
- [ ] Kept working in this chat until the context guard said HAND OFF NOW (about 1 million tokens), also after a compaction (Rule 7); at that point: committed at a safe boundary, wrote the hand-off file, started the new chat myself, and stopped here
- [ ] Checked collisions against the overall plan; logged any in the Decisions log
- [ ] Ran every command myself (Rule 6); any owner-run command has a stated exception and is labelled
- [ ] Ran the full verification in this chat; output read and saved to `artifacts/`; all criteria evidenced
- [ ] Wrote `verification.md` and the summary in `PROGRESS.md`, then ticked the box and set `DONE`
- [ ] Committed `stage-NN: <title>` after reviewing the staged diff; verified with `git status` / `git log` (Rule 6A)
- [ ] Merged into `main` after `DONE`; re-ran `uv run pytest -q` and `make check` on the merged result (green); recorded hashes in `worklog.md`
