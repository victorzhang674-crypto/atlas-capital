# Hand-off 8 — after the Phase 4 checkpoint: Stage 38's calibration sample — 2026-12-10

- **Original request (owner's words):** "Run a new sample first" (2026-12-10). This answers Stage 38's brief note 1: the "min conviction to open (0.55)" threshold is calibrated on a live sample before Stage 38 relies on it. It is not "keep 0.55 knowingly".
- **Why a hand-off:** the chat that did Tier 4 (the continuation of [hand-off 7](2026-12-10-phase4-checkpoint-7.md)) was compacted by the app before a hand-off could be written. Rule 7.7: its state was rebuilt from git. The worktree was clean at `babb244` = `origin/main`. That chat then took the owner's question about 0.55 and this decision, and wrote this file.
- **Stage / status:** the Phase 4 checkpoint (Stages 29–36) is complete (Tiers 1–4; [report §9](../stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md#9-done-in-this-checkpoint-tier-4)). The current stage is **38 — Pod framework & Fundamental L/S pod — `NOT STARTED`**. Stage 37 is `DONE`.
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` at `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f`. The last commit is the one that carries this file, on top of `babb244` "phase-4 checkpoint: Tier 4 records (git, CI)". CI passed on `babb244`: runs 48557800036 (branch) and 48557800336 (`main`).

## Blocker (owner only)
- **The DeepSeek account has no credit.** Checked on 2026-12-10 with `GET https://api.deepseek.com/user/balance` (a balance query, not an LLM call; the key was not printed): `is_available: false`, `total_balance: -0.22` CNY.
- Only the owner can top the account up; the AI never makes payments.
- **Cost:**
  - a sample name costs about USD 0.10 (Tier 3 measured this; it is double the earlier assumption);
  - the 14 unfinished names cost about USD 1.4, plus the −0.22 CNY debt;
  - the owner has not yet approved an amount for this run. Ask for it together with the hard stop, for example USD 2.0.

## What the sample is (already on file)
- **The script:** [`phase4-checkpoint-tier3-sample.py`](../stages/stage-36-research-director/artifacts/phase4-checkpoint-tier3-sample.py), steps `pick` and `run`.
- **The pre-registration:** the Stage 36 worklog, entry "2026-12-10 — Phase 4 checkpoint, Tier 3 item 1: live sample, pre-registration". It covers:
  - 18 names picked by rule on 2026-11-24 (`sample.json`): 6 bottom-decile, 6 middle and 6 top-decile names by the multi-factor score;
  - the whole research team on each name;
  - stop rules: no new name after USD 0.95; a hard stop at USD 1.5; a failed name is never retried.
- **Results so far:** 4 names completed: ADI SHORT 0.60, CL FLAT 0.25, EVRG FLAT 0.15, EXC LONG 0.30.
- **Not run:** 14 names failed on HTTP 402, for lack of credit: GD, HAS, HBAN, ILMN, IR, ITW, KDP, MRNA, NI, NVDA, PM, Q, RSG, WYNN.
- **The earlier waiver:** the owner accepted the 4 names under a Rule 1.4 waiver. "Run a new sample first" supersedes that waiver for Stage 38's threshold; the waiver stays on record as the checkpoint's decision.

## Next steps, in order
1. **Rule 7.6.**
   - Check the branch, a clean `git status` and `git log -3`.
   - Check CI on HEAD's full SHA through the GitHub API (`allowed_domains: api.github.com`).
2. **Check the balance** as above, with `allowed_domains: api.deepseek.com`.
   - If it is still not available, tell the owner the exact figure and stop. Nothing else can be done before the top-up.
   - Also confirm the owner's spend approval and hard stop.
3. **Start Stage 38 by its protocol (Rule 4).**
   - Run the gate: Stage 37 is `DONE` with evidence, and `uv run pytest -q` is green (expect 8307 passed).
   - Set up the stage branch, copy `Planning/stages/_template/`, and write `plan.md` from `brief.md`.
   - Plan task 1 is the calibration sample of brief note 1. Then execute the plan in one go (owner's standing preference).
4. **Before any live call, write down in Stage 38's `plan.md` / `worklog.md`:**
   - **the calibration rule.** The brief's example is the share of non-FLAT theses that should open. State it as a number, and say which quantity it applies to: thesis conviction, or conviction × agent trust;
   - **the sample definition.** Recommended: complete the 14 pre-registered names on 2026-11-24 with the same script and settings, so that the names stay picked by rule before any outcome was seen;
   - **amended stop rules.** For example: no new name after USD 1.5, hard stop USD 2.0, or what the owner approves.
   - Never tune the threshold on backtest returns or the hold-out.
   - Note that the conviction cap (`config/fund.yaml` `research.director` `conviction_floor` 0.35 + `conviction_slope` 0.60 × |debate balance|) means 0.55 needs |balance| ≥ 0.33 unless a cited divergence note lifts the cap. Count how many sample theses hit that cap.
5. **Run the sample, then derive the threshold.**
   - Run in the background, with the main lake read only (the script's docstring has the environment variables).
   - Derive the threshold by the written rule.
   - Put the value in `config/pods/fundamental_ls.yaml`, not in code.
   - Record the sample, the rule and the value in the Decisions log.
   - Then continue Stage 38's other tasks.

## Decisions taken / owed
- Taken: run a sample before relying on 0.55 (owner, 2026-12-10).
- **Owed by the owner:**
  - the top-up;
  - the spend amount and hard stop;
  - optionally, the share of theses that should open. Otherwise the new chat proposes one and records it before the run.

## Environment notes
- The project memory file `atlas-sandbox-commands.md` has the sandbox commands:
  - uv: `UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`;
  - commits: `PRE_COMMIT_HOME=$TMPDIR/pre-commit`;
  - pushes: `allowed_domains: github.com`;
  - the main checkout is fast-forwarded through the Terminal panel.
- The live key comes from the main checkout's `.env` (`DEEPSEEK_API_KEY`). Never print it.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `Planning/stages/stage-38-pod-framework/brief.md` (note 1), the Stage 36 worklog's 2026-12-10 entries, the sample script.

## Not yet verified (re-run before any claim)
Everything for Stage 38. Nothing of it has started.
