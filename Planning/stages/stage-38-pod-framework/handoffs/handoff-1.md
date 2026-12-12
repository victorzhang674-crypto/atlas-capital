# Hand-off 1 — Stage 38 — 2026-12-12

- **Original request (owner's words):** "please plan, execute and audit stage 38".
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 1 done).
- **Branch / worktree / last commit:** `claude/mystifying-yalow-83a33b` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/mystifying-yalow-83a33b` · the commit "stage-38 (part 1): gate, plan, calibration pre-registration, drafts, hand-off 1" (parent `9b9d28b` = `main` = `origin/main`).
- **Why a hand-off:** the context guard reached 61% while the 13-minute gate ran (Rule 7).

## Done so far (with evidence)
- Gate: `uv run pytest -q` on `9b9d28b` → 8307 passed, 87 deselected, exit 0 (`artifacts/gate-pytest.txt`). Stage 37 is DONE with ALL CRITERIA VERIFIED. The venv in this worktree is installed (`uv sync --group dev`, exit 0).
- Owner's answers (2026-12-12, in [worklog.md](../worklog.md)):
  - calibration sample: "Top up, run all 14": no new name after USD 1.6, hard stop USD 2.0;
  - threshold rule: "Keep 0.55 if 20–80% open". The threshold applies to the thesis conviction.
- [plan.md](../plan.md): readings R1–R9, decisions D1–D11, Tasks 0–10. Task 0 and Task 1's pre-registration are ticked.
- [worklog.md](../worklog.md): the pre-registration, written before any run (do not edit it).
- `PROGRESS.md`: Stage 38 `IN PROGRESS`; two Decisions log rows (the calibration rule; R1–R9).
- [`artifacts/calibration-sample.py`](../artifacts/calibration-sample.py): steps `check` (offline), `run` and `pool`. Never run yet.
- **Unverified drafts** in [`handoffs/drafts/`](drafts/): `base.py`, `mandate.py`, `registry.py` and `fundamental_ls.py`, destined for `src/atlas/agents/pods/`. They were never imported or run. No tests are drafted, and nothing is in `src/` or `tests/` yet.

## Current position
Plan Task 1 is waiting for the top-up: the balance was 4.84 CNY at 2026-12-12 and needs at least 11.5 CNY. Task 2 is next.

## Next steps, in order
1. **Rule 7.6.** Check the branch, `git status`, `git log -3` and CI on HEAD's full SHA. The gate is green on `9b9d28b`; this commit touches only `Planning/`, so a re-run is optional. Every Task 2–9 step runs its own tests.
2. **Balance query** (`allowed_domains: api.deepseek.com`; key from the main checkout's `.env`, never printed):
   - if it shows ≥ 11.5 CNY, run `artifacts/calibration-sample.py check`, then `run` in the background (environment variables in the script's docstring; log to `artifacts/calibration-sample-run.txt`), then `pool`;
   - apply the pre-registered rule; put the value in `config/pods/fundamental_ls.yaml` and its mirrored default in `_default_pods()` (R9); record it in the Decisions log and the worklog.
   - If the balance is still short, continue with step 3 and query again later. If it is still short at the end of Task 9, tell the owner the figure (the stage cannot be DONE without the calibration, unless the owner waives it under Rule 1.4).
3. **Tasks 2–9, test-first** (plan.md lists every test). Write each test, run it red, copy and fix the draft, run it green. Fixes the drafts need:
   - **config (Task 3):**
     - add `PodMandate` and `PodPMConfig` to `atlas.core.config` (D2), with `mandate: PodMandate = Field(default_factory=PodMandate)` and `pm: PodPMConfig | None = None` on `PodConfig`;
     - `_default_pods()` gives `fundamental_ls` the mandate (30 names, gross 0.60, horizon 21–126) and `PodPMConfig()`;
     - add the same block, commented, to `config/pods/fundamental_ls.yaml`;
   - **`base.py`:**
     - `Pod.is_due` weekly logic: `calendar.sessions(start, end)` returns the sessions in [start, end]; check the holiday-Monday case;
     - `outlook_of` uses `getattr(value, "low_quality")` (fine);
     - the audit payload must be canonical-JSON-able (`details` holds only plain values);
   - **`mandate.py`:**
     - after `model_copy` it re-validates through `PodProposal.model_validate`. Check that `target_weights` survives `model_dump` (FrozenDict → dict);
   - **`fundamental_ls.py`:**
     - remove the `_ = math` placeholder;
     - look for an existing trading-days-per-year setting before keeping `TRADING_DAYS_PER_YEAR = 252` (grep found none; if none, add `PodPMConfig.trading_days_per_year`? No: 252 is the `View` contract's documented constant, so define it in `atlas.core.types.portfolio` next to `View` and import it);
     - write the prompt `src/atlas/agents/prompts/pod_fundamental_ls.j2` (version 1; system: role, the rules of R7, actions per kind, pairing, max names and slots, cite evidence; user: candidates, holds, forced exits as information, the evidence block, the memory block). Mirror `director.j2`'s partial includes;
     - check that `BaseAgent` passes `prompt_inputs` with the reserved keys excluded (the draft returns none of them);
     - `PodContext.outlook` is `Any`: consider typing it `MacroOutlook | OutlookResult | None`, importing `OutlookResult` from `atlas.orchestration.team` only if that creates no import cycle (otherwise define a Protocol in `base.py`);
   - **package:** `src/atlas/agents/pods/__init__.py` with the public API; a `test_pods_package.py::test_public_api` like the other packages'.
4. **Task 9** integration: the recorded Stage 36 theses are in `tests/fixtures/recorded/stage-36-research-{aapl,jpm,xom}-2024-05-01/`. Find each thesis JSON there. The DataView needs those tickers in its `sp500` universe and sectors; build a small fixture lake (see `tests/unit/agents/agent_world.py` and the debate/fundamental worlds) or keep the universe check by a lake with AAPL/JPM/XOM instruments. Add the synthetic SHORT/FLAT/INVALIDATED/pair cases (brief note 2).
5. **Task 10:**
   - run the brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage and mutation (mutmut recipe in the memory file / Stage 37 `artifacts/mutation/`);
   - self-audit; write `verification.md`; `PROGRESS.md` handoff note;
   - Backlog lines: the Stage 39/40 pod mandates (their YAMLs keep the permissive defaults); Stage 41 applies pod trust, not the Director's again; `docs/pods.md`;
   - commit `stage-38: Pod framework & Fundamental L/S pod`; merge into `main` (check `git merge-base --is-ancestor main HEAD` first); merged-result checks; push (`allowed_domains: github.com`); CI via `api.github.com` by full SHA.

## Open problems / suspicions
- The drafts are unverified and may not import.
- The pairing rule (`select_opens`) puts any pair ahead of a stronger single name when slots bind (plan D5). That is a judgement call, stated in the plan; the audit should look at it again.
- R8 clips the horizon of short theses (for example EXC at 15 days) up to 21 at the same annual rate. Stage 41 sees the clipped horizon.

## Decisions taken / owed
- Taken (owner): the sample, the stop rules and the rule (above).
- Owed by the owner: the DeepSeek top-up to at least 11.5 CNY (about USD 1.6).

## Environment notes
- Every uv command: `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`.
- Commits: `PRE_COMMIT_HOME=$TMPDIR/pre-commit` plus the same `UV_CACHE_DIR`.
- Today the serial suite took 13 min.
- Never edit `src/`, `tests/` or `config/` while a recorded check runs.
- More notes are in the project memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md`, `worklog.md`, `handoffs/drafts/*`, `Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-tier3-sample.py`.

## Not yet verified (re-run before any claim)
Everything in Tasks 1–10. Only the gate (8307 passed on `9b9d28b`) ran in chat 1.
