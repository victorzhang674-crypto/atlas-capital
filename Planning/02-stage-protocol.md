# Stage Protocol — how every chat works

Every stage is built in **one fresh chat**. This file is the contract each chat follows, so that a chat with no memory of earlier ones can pick up cleanly.

> [`Project.md`](../Project.md) governs everything here: read-first, verify before claiming done, the overall plan wins collisions, and strict stage order. If this file and `Project.md` disagree, `Project.md` wins.

## 1. Kick-off prompt (paste this to start a stage)

```
We are building Atlas Capital, a multi-agent hedge fund simulator.
Start Stage NN.

This chat is the stage's orchestrator (Project.md Rule 9): it runs on Claude Opus 5.6 at
effort "Extra" (xhigh) in ultracode mode (Rule 9.8: multi-agent workflows for its
planning, decisions and reviews), plans, decides and advises, and never executes. It confirms its model
and effort with get_session "self" first. Executors (Claude Sonnet 5.6, medium) do the work and
ask it when stuck; an auditor (Claude Sonnet 5.6, high) audits the whole stage before DONE.

0. Read Project.md in full first, then state the current stage and its status and your role.
   Run the Rule 4 gate check: Stage NN-1 must be DONE with a Verification evidence block in
   Planning/PROGRESS.md and in its folder's verification.md, and `uv run pytest -q` must be green. If either check fails, stop and
   report; do not begin Stage NN.
1. Read Planning/README.md, Planning/01-master-roadmap.md (the overall plan),
   Planning/00-design-spec.md (skim; read the sections the stage cites),
   Planning/02-stage-protocol.md, Planning/PROGRESS.md and Planning/stages/stage-NN-<slug>/brief.md.
2. Read CLAUDE.md and the "Handoff notes" of the previous stage in PROGRESS.md.
3. Use the Superpowers writing-plans skill to expand the stage brief into a bite-sized TDD plan
   saved in the stage folder (an executor copies Planning/stages/_template/ into
   Planning/stages/stage-NN-<slug>/ first), then start the executors at once (Rule 9.2) to
   execute it task by task (executing-plans / TDD), logging each step in worklog.md.
   Record all stage work in that folder (Project.md Rule 2A); code and tests go in src/atlas/ and tests/.
   If anything collides with the overall plan, follow the overall plan and log it (Project.md Rule 3).
4. Finish with the Definition of Done in 02-stage-protocol.md. When the executors report the
   stage complete, start the auditor (Rule 9.2). Claim DONE only after the full verification has
   run in this stage part, the auditor's Audit block says PASS, and the evidence is recorded
   (Project.md Rules 1 and 9.5).
```

> If the Superpowers plugin is not enabled, follow the same steps by hand: write the plan file first, then do red → green → refactor for each task.

## 2. Inside the chat

0. **Roles (`Project.md` Rule 9).** The stage's main chat is the **orchestrator**: Claude Opus 5.6 (`claude-opus-5-6`) at effort `xhigh` ("Extra") in ultracode mode (Rule 9.8), checked with `get_session` `"self"` before anything else. It plans (writes `plan.md`), decides and advises, using workflows for every substantive piece of that work, and never executes: no code, tests, commands that change anything, or git. It starts **executors** (`start_session` with `model: "claude-sonnet-5-6"`, `effort: "medium"`, `use_worktree: false`), which do every step below that writes code or records or runs a command, and ask the orchestrator (`SendMessage` to its session id) whenever they face a problem or a decision they cannot make. When the executors report the stage complete, it starts the **auditor** (`model: "claude-sonnet-5-6"`, `effort: "high"`), which audits the whole stage (step 12). In the steps below, "the AI" means the role that Rule 9 gives the step to.
1. **Gate check (≤10 min, required).** Read `Project.md`. Confirm the previous stage is `DONE` in `PROGRESS.md` and that its folder's `verification.md` says **ALL CRITERIA VERIFIED**, and run `uv run pytest -q` to confirm the baseline is green. If either check fails, **do not start this stage**: report it, and work only on bringing the previous stage to `DONE` (`Project.md` Rule 4). Then set this stage to `IN PROGRESS` in `PROGRESS.md`.
2. **Set up the stage folder and plan.** Copy `Planning/stages/_template/` (`plan.md`, `worklog.md`, `verification.md`, `artifacts/`) into `Planning/stages/stage-NN-<slug>/`, next to `brief.md`. Turn the brief's *Tasks* into 2–5-minute steps, each with exact file paths, the test to write, the command to run and the expected result, and save them in that folder's `plan.md`. From here on, every work record of the stage (log entries, outputs, reports) goes in this folder; only code and tests go in `src/atlas/` and `tests/` (`Project.md` Rule 2A).
3. **Build test-first, in plan order.** For each task: write a failing test → run it and see it fail → write the minimal code → see it pass → refactor → run the module's tests. A task is complete only once its tests have been run and passed in this chat.
4. **Stay in scope.** Anything outside the stage's *In scope* list goes into `PROGRESS.md › Backlog`, not into the code. Never build any part of a later stage early.
5. **Resolve collisions with the overall plan.** If the brief, the stage plan or the code conflicts with `01-master-roadmap.md` or `00-design-spec.md`, follow the overall plan and log the collision in the Decisions log. Do not edit the overall plan without the owner's approval.
6. **Use no real network calls in unit tests.** Use recorded fixtures under `tests/fixtures/` (VCR-style JSON/Parquet) or fakes. Live-network tests are marked `@pytest.mark.live` and skipped by default.
7. **Use no real LLM calls in unit tests.** Use `FakeLLM` (from Stage 24) with scripted responses. Live-LLM tests are marked `@pytest.mark.llm`.
8. **Quality over convenience.** In every task, pick the approach that best serves a correct, point-in-time-honest, robust and well-performing trading system, not the quickest one. Cut no corners. Record meaningful trade-offs in `worklog.md`, and put out-of-scope improvements in the Backlog (`Project.md` Rule 8).
9. **Hand off only when the context is full.** A chat keeps working until its context reaches about 1 million tokens. The AI cannot see its own context size, so the context guard (`tools/context_guard.py`, run by the hooks in `.claude/settings.json`) measures it and says **HAND OFF NOW** from 930,000 tokens, which leaves room for the hand-off. The message is obeyed at once: stop at a safe boundary, commit, write `handoffs/handoff-<k>.md` and start the new chat yourself. Never hand off earlier because of size. If the chat is compacted before that, check the true state in git and the stage files and carry on in the same chat (`Project.md` Rule 7; see §7).
10. **Do all git work yourself.** Branching, committing, merging `main` in, resolving conflicts and merging the finished stage into `main` are done and verified by the AI (`Project.md` Rule 6A).
11. **Run every command yourself.** Installs, tests, checks, data syncs, backfills, servers and visual checks are all run and inspected by the AI. Long jobs run in the background. The owner is never asked to run or check something unless a `Project.md` Rule 6 exception applies, and then the AI states the exception, gives the exact command, and keeps the item `BLOCKED` until it sees real output.
12. **Audit before DONE (`Project.md` Rule 9.1, 9.5).** The auditor checks that the output matches `plan.md` and `brief.md`, re-runs `uv run pytest -q`, `make check` and the brief's Verify commands itself, and checks that nothing is missing. It writes an `#### Audit — Stage NN — YYYY-MM-DD` block in `verification.md` (verdict `PASS` or `FAIL`, numbered findings) with raw output under `artifacts/audit/`. On `FAIL` the orchestrator assigns the fixes to an executor, and the auditor re-audits until `PASS`.

## 3. Definition of Done (every stage)

A stage is `DONE` only when **every** box below is ticked from checks **run in this chat** (`Project.md` Rule 1; under Rule 9, "this chat" means the role chats of the stage's current part). Otherwise its status stays `IN PROGRESS` or `BLOCKED`.

- [ ] The roles ran on their models (`Project.md` Rule 9): orchestrator `claude-opus-5-6` at `xhigh` in ultracode mode (workflow run ids recorded), executors `claude-sonnet-5-6` at `medium`, auditor `claude-sonnet-5-6` at `high`, each confirmed and stated at its start; the orchestrator executed nothing.
- [ ] The auditor's `#### Audit` block in `verification.md` says `PASS`, from its own re-run of the full verification, with raw output in `artifacts/audit/`.

- [ ] Every acceptance criterion in the stage brief is met, each with named evidence (a test, a command output, or a file).
- [ ] The stage brief's `## Verify` commands were run **by the AI** in this chat and their output read (`Project.md` Rule 6).
- [ ] `uv run pytest -q` is green, with no tests skipped beyond the `live`/`llm` markers.
- [ ] `uv run ruff check . && uv run ruff format --check .` are clean.
- [ ] `uv run mypy src/atlas` is clean (strict for `core`, `risk`, `accounting`, `execution`).
- [ ] New public functions and classes have docstrings that state units (for example "weights as a fraction of NAV", "returns are simple, daily").
- [ ] Every new config key is in `config/*.yaml` with a comment and in `atlas.core.config` with a default.
- [ ] The stage folder holds `plan.md`, a complete `worklog.md`, and raw verification output in `artifacts/`.
- [ ] A **Verification evidence** block (format in `Project.md` §1.5) is written in the stage folder's `verification.md` and summarised in `PROGRESS.md` with a link, *then* the stage is ticked and set to `DONE`, along with the date, key files, decisions made, backlog items and **Handoff notes** for the next stage.
- [ ] One git commit: `stage-NN: <title>` (plus the attribution trailer if the assistant adds one), made by the AI after reviewing the staged diff, then verified with `git status --short` and `git log` (`Project.md` Rule 6A).
- [ ] The stage branch is merged into `main` by the AI, `uv run pytest -q` and `make check` are re-run on the merged result and are green, and the commit and merge hashes are recorded in `worklog.md`. The owner runs no git commands.

## 4. Engineering conventions

| Topic | Rule |
|---|---|
| Layout | `src/atlas/<package>/`; tests mirror it under `tests/unit/<package>/` |
| Types | Pydantic v2 models for contracts crossing packages; `@dataclass(frozen=True)` for internal values |
| Money | `float` for analytics; **`Decimal`** for the ledger, cash and fees (Stage 52) |
| Weights | Fractions of NAV (0.05 = 5%); short positions are negative |
| Returns | Simple daily returns unless the name says `log_` |
| Time | Timezone-aware UTC `datetime`s internally; `date` for trading days; never call `datetime.now()` outside `atlas.core.clock` |
| Data access | Only through `DataView` (from Stage 13). Code that reads the lake directly from strategy or agent code fails review |
| Randomness | Every stochastic function takes `seed` / `rng` |
| Errors | Custom exceptions in `atlas.core.errors`; never swallow an exception silently; fail safe means no new risk |
| Logging | `structlog` through `atlas.core.logging.get_logger`; carry the `run_id` |
| Config | Nothing hard-coded: limits, windows and thresholds live in YAML and are read through `AtlasConfig` |
| Prompts | Jinja2 templates in `src/atlas/agents/prompts/`, versioned by a header comment `{# version: N #}` |
| LLM outputs | Always Pydantic-validated; on a validation failure retry once with the error shown, then fail safe |
| Performance | Vectorise with pandas/numpy; nested Python loops over tickers×dates are not allowed |

## 5. Test conventions

- Unit tests are fast (the whole suite runs in under 60 s until Phase 8).
- Shared fixtures go in `tests/conftest.py`: `tiny_universe` (5 tickers, 300 days of synthetic prices with known properties), `fake_llm`, `sim_clock`, `tmp_lake`.
- Use synthetic data with **known answers** for maths (for example a GBM with a known volatility, so the estimated vol lands within tolerance).
- **Look-ahead tests:** every data path has a test that asks for data after `as_of` and asserts `LookAheadError`.
- Use property-based tests (hypothesis) for accounting invariants (for example, cash plus market value equals NAV).
- Integration tests live in `tests/integration/` and may take longer; mark them `@pytest.mark.integration`.

## 6. Handoff note template (append to PROGRESS.md)

```
### Stage NN — <title> — DONE YYYY-MM-DD
- Built: <modules / CLI commands>
- Key interfaces: <signatures later stages rely on>
- Decisions: <choices made, with reasons>
- Collisions with the overall plan: <none | what collided and how it was resolved>
- Deviations from brief: <none | what and why>
- Known gaps → backlog: <items>
- Next stage should know: <gotchas>

- Stage folder: [stages/stage-NN-<slug>/](stages/stage-NN-<slug>/)

#### Verification evidence — Stage NN — YYYY-MM-DD
(summary of the block in the stage folder's verification.md: real output from this chat)
Full evidence: [verification.md](stages/stage-NN-<slug>/verification.md)
```

## 7. When the context is full

When the context guard says HAND OFF NOW (about 1 million tokens, `Project.md` Rule 7), or the owner asks for a new chat:

1. Stop at a safe, green test boundary.
2. Commit `stage-NN (part k): …` on the stage branch, with the Rule 6A checks.
3. Note in `worklog.md` exactly where part k stopped.
4. Write `Planning/stages/stage-NN-<slug>/handoffs/handoff-<k>.md` in the format given in Rule 7.3, and commit it.
5. Mark the `PROGRESS.md` handoff note *partial*, with status `IN PROGRESS`.
6. **Start the new chat yourself** with the call Rule 7.4 names: load `mcp__ccd_session__start_session` with ToolSearch (`select:mcp__ccd_session__start_session`), then call it with `initiation: "user_asked"`, `context: "fresh"`, `use_worktree: false`, a `title` such as "Continue Stage NN (part k+1)", a `background` of at least 80 characters and a `prompt` telling the new chat to read `Project.md`, `PROGRESS.md` and the hand-off file, check the recorded state against git and the tests, and continue from "Next steps". Never use `hand_off_to_session` (it forks the full conversation, which is what ran out) or `initiation: "own_initiative"` (it only shows a card; nothing starts). If the app refuses the start because the turn was started by a background-task notification, end the turn naming the hand-off file and start the chat first thing in the owner's next turn.
7. Tell the owner where the hand-off file is, link the new chat, and stop working on the task in this chat for good. Before step 6, list the linked sessions: if one already continues the task, start nothing (`Project.md` Rule 7.4). If the app wakes this chat again later, it names the chat that owns the task and does nothing else (`Project.md` Rule 7.5).

**Under `Project.md` Rule 9.6,** every role chat obeys its own context guard, and a continuation keeps the role, model and effort of the chat it continues. An executor or auditor that hands off sends its hand-off path to the orchestrator and stops; the orchestrator starts its continuation (step 6, with the same `model` and `effort`). An orchestrator that hands off has an executor commit its hand-off file, starts its own continuation (leaving `model` and `effort` out so that it inherits them), and messages every live role session with the new orchestrator's id.

The stage is `DONE` only after its final part passes full verification and the auditor's audit in the part that claims it. The next stage cannot start before then.
