# Hand-off 4 — Phase 4 checkpoint (Stages 29–36), Tier 3 — 2026-12-10

- **Original request (owner's words):** "This is a checkpoint for phase 4. This is for determining whether Stage 29 - Stage 36 work has all been done and identify the gaps and some of the improvements can be made. Please help me to start with the implementation". Then "Start items 1 and 2" (done) and "Start items 3 and 4" (done). **Now: "Start Tier 3"** (2026-12-10). That covers all three Tier 3 items of the report, including the live sample's spend of about USD 1.
- **Why a hand-off:** the original chat was compacted (Rule 7.7), so it does no work itself and hands each approved batch to a fresh chat. No Tier 3 work has started.
- **Stage / status:** not a stage (checkpoint work, Rule 7.3). The current stage stays **38 — Pod framework — `NOT STARTED`**. Tier 1 and all of Tier 2 are done, verified and merged.
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f` · this hand-off's commit is on top of `f45e97d` "phase-4 checkpoint (records): Tier 2 items 3-4 push, CI, main fast-forward". Before this hand-off:
  - `HEAD` = `origin/main` = `f45e97d` and the tree was clean.
  - CI succeeded on `f45e97d` on the branch (run 48482952738) and on `main` (run 48482952744).
- **Earlier hand-offs:** [1](2026-12-07-phase4-checkpoint.md), [2](2026-12-07-phase4-checkpoint-2.md), [3](2026-12-09-phase4-checkpoint-3.md).
- **Report** (read §3, §4 Tier 3, §6–§7): [phase4-checkpoint-2026-12-07-report.md](../stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md).
- **Codex audit:** `Planning/audits/codex-audit-2026-12/REPORT.md`, rows A4, A5, A12 (and A14, which A4 feeds).

## Done so far
- Audit, then Tier 1: `60c1fa6`.
- Tier 2 items 1–2: `d6cc2f6`, `3b083c6`, `43e293d`, `de19654`. The XOM thesis is now FLAT 0.15.
- Tier 2 items 3–4: `3abe9e5` and `f45e97d`.
  - Item 3: catalyst dates must be stated by their source, through `checks.stated_days`. No re-record was needed.
  - Item 4: a note in Stage 38's brief about calibrating the 0.55 threshold against a pre-registered sample and testing with SHORT and FLAT theses.
- Suite at `3abe9e5`: 8214 passed (reported by that chat; CI green).

## Tier 3 items (report §4)
1. **(36) Pre-registered live thesis sample:** 15–20 theses on one date. Names are picked by rule, including the Stage 37 screen's bottom decile so that some bearish cases appear. Measure:
   - the direction mix;
   - the conviction and band distribution;
   - the low-quality rate per analyst;
   - cost and time per name.

   Budget about USD 1 (DeepSeek).
2. **(26, 29–34) Codex A4/A5:** numbers bound to labels and units outside the quant analyst.
   - A4 (High): a Hurst exponent of 0.50 passed as a hedge ratio of 0.50; a cited percentile of 25% passed as a unitless 25; and `checks.py` accepts a cited −5% as support for +5%. Fix sign and unit binding in the shared checker, plus label binding for the recognised labels.
   - A5 (Med): the repair excerpt can hide the offending number. Hidden numbers are already named; finish the remaining ambiguity.
   - Backlog lines 604, 609, 615, 622, 623 (B3) point here.
3. **(24) Codex A12:** the budget reservation is an estimate, `src/atlas/llm/budget.py:70` and `gateway.py:475`.
   - Reserve a provider-specific upper bound over the full request, including serialization overhead and max output tokens.
   - Define reconciliation for usage that is unknown or higher than the reservation.
   - The existing daily-budget test (3 × USD 1 calls against a USD 2.50 cap) must stay meaningful.
   - Backlog line ~656.

## Next steps, in order
1. Follow Rule 0 and Rule 7.6:
   - Read `Project.md`, `Planning/PROGRESS.md`, this file, the report and the audit rows.
   - Check `git status -sb` and `git log --oneline -3`.
   - Re-run `uv run pytest -q` in the background (about 11 min; expect about 8214 passed) and record the result.
2. **Order the items: A12 and A4/A5 first, the live sample last.** Then the sample runs on the final validators and the final budget accounting. If you choose otherwise, record why in the report.
3. **For each code item:**
   - Write tests first and save the red output.
   - Make them green.
   - Run the item over every recorded fixture under `tests/fixtures/recorded/` before settling the design.
   - A recorded answer that fails a stricter validator needs a repair turn that the cache does not hold. It must be re-recorded live, with a pass criterion written in the worklog before the live run. Do not weaken the rule to keep fixtures (Rule 8).
   - Record each item in the owning stage's `worklog.md` / `verification.md`:
     - A4/A5 → Stage 26 (`checks.py`; check which stage built it) and the analysts' stages as needed.
     - A12 → Stage 24.
   - Save raw output under that stage's `artifacts/phase4-checkpoint-tier3-…`.
   - Update `docs/` where behaviour is documented.
4. **Live sample, pre-registered.**
   - Before running anything, write these into the Stage 36 worklog:
     - the date;
     - the name-selection rule (including the Stage 37 screen's bottom decile, picked by rule and not by hand);
     - the metrics;
     - the stop rules (budget cap, failure handling);
     - what result would change the Stage 38 threshold note.
   - Run live with the key from `.env` (never print it), in the background.
   - Save the per-name results and a summary table under `Planning/stages/stage-36-research-director/artifacts/`.
   - Do not tune anything on the sample's outcome.
   - Report the conviction distribution in the form Stage 38's brief note asks for.
   - Decide with the owner whether any of the sample becomes recorded fixtures. Do not add them unasked: the fixtures are only AAPL, JPM and XOM.
5. **Full verification:**
   - `uv run pytest -q`
   - `make check`
   - the Verify commands of the stages touched
   - AAPL/JPM/XOM `atlas research … --replay`
   - `make test-integration`
   - a secrets scan of anything recorded or saved.
6. **Records:**
   - report §8 "Done in this checkpoint (Tier 3)";
   - PROGRESS: "Last updated", a Decisions-log row and the Backlog lines A4/A5/A12 closed or updated;
   - the worklogs.
7. **Git (Rule 6A):**
   - Review the staged diff, then commit `phase-4 checkpoint: Tier 3` with the trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. One commit per item is fine if clearer.
   - Push with `git push origin HEAD:refs/heads/claude/musing-dewdney-1bcc3f` (`-u` fails in the sandbox).
   - Fast-forward `main` with `git push origin HEAD:refs/heads/main`, after checking that `origin/main` is an ancestor.
   - Check CI by full SHA on both, and record the hashes and the CI results.
8. **Report to the owner:**
   - what changed;
   - the sample's findings (direction mix, convictions vs 0.55, low-quality rates, cost);
   - anything re-recorded and its cost;
   - what is left (Tier 4 housekeeping, any new Backlog).

## Open problems / suspicions
- A stricter A4 validator may fail recorded answers in several bundles, which would mean live re-records (cents each).
- The live sample needs the main lake. This worktree has no lake (integration tests skip 15). The main lake is in the main checkout's `data/` (see memory `atlas-sandbox-commands`, and hand-off 2 for how the lake was reached). Reading it is allowed; writing it needs the owner's Terminal panel route.

## Decisions taken / owed
- Taken: Tier 3 approved by the owner ("Start Tier 3"), including the live spend of about USD 1.
- Owed to the owner, at the end:
  - whether sample theses become fixtures;
  - any spend beyond about USD 1.5;
  - Tier 4.

## Environment notes
- Memory `atlas-sandbox-commands` covers: uv env vars, `.env` secrets, allowed domains, owner-terminal git and CI.
- Live key, never printed: `export DEEPSEEK_API_KEY=$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)`.
- Pass `allowed_domains` (`github.com`, `api.github.com`, the DeepSeek host) to the commands that need them.
- Never pass `-p no:logging` to pytest. Run long jobs in the background.
- No local `main` ref resolves from this worktree. Use `refs/remotes/origin/main`.

## Files to read first
- `Project.md`
- `Planning/PROGRESS.md`
- this file
- the report
- the Codex audit rows A4, A5, A12
- `src/atlas/agents/research/checks.py`
- `src/atlas/llm/budget.py`, `src/atlas/llm/gateway.py`
- `Planning/stages/stage-36-research-director/artifacts/record_bundles.py` (live and record tooling)
- Stage 37's screen code and docs (for the bottom decile)

## Not yet verified (re-run before any DONE claim)
Everything in Tier 3. The green suite at `f45e97d` was reported by the previous chat. Re-run it in step 1.
