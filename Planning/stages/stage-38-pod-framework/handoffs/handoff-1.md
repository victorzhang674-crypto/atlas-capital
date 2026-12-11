# Hand-off 1 — Stage 38 (Pod framework & Fundamental L/S pod) — 2026-12-11

- **Original request (owner's words):** "Run a new sample first" (2026-12-10); then, after the top-up, "Topped up, approved" (2026-12-11): spend about USD 1.4 on the 14 unfinished sample names, no new name after USD 1.5, hard stop USD 2.0, and the calibration rule as proposed (worklog, task 1 pre-registration). Then continue Stage 38.
- **Why a hand-off:** the context guard reported 60% of the compaction point (Rule 7).
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 2 done).
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f` · the commit carrying this file, on `4aadc90` "stage-38 (part 2): pod config, base, registry, mandate clip, L/S rules" (pushed). `main` = `origin/main` = `9b9d28b` (not moved; the stage merges into `main` only when `DONE`).

## Done so far (evidence in [worklog.md](../worklog.md))
- Rule 7.6 for hand-off 8 checked; CI on `9b9d28b` green (runs 48597373817, 48597374642).
- Gate: Stage 37 `DONE`; `uv run pytest -q` → 8307 passed, 87 deselected, exit 0 (`artifacts/gate-pytest.txt`).
- `ff39795` stage-38 (part 1): folder from template, `plan.md` (D1–D7, tasks 1–8), task 1 pre-registration in `worklog.md` and `plan.md`, script `artifacts/calibration-sample.py`.
- Task 1 live run **started in the background by the previous chat** (see "Long job" below).
- `4aadc90` stage-38 (part 2): tasks 2–5 done test-first (pod config mandate/open rules, `Pod`/`PodBook`/P&L hooks/registry, mandate clip with property test, Fundamental L/S rules with synthetic SHORT/FLAT/INVALIDATED theses, D8 `PodProposal.exits`). Pods + core tests 1185 passed; ruff, format, mypy clean; whole suite in parallel 8433 passed (7 `live` network tests failed only because `-m "not timing"` re-selected them).

## Long job still running (started by the previous chat)
- Live sample of the 14 names, from `git archive ff39795` at `/tmp/claude-501/s38/extract`. Log: `/tmp/claude-501/s38/calibration-sample-run.txt` (one JSON line per name; the last line is `exit N`). Output: `/tmp/claude-501/s38/extract/Planning/stages/stage-38-pod-framework/artifacts/calibration-sample/` (`<sym>.json`, `<sym>-llm_cache.jsonl.gz`). At hand-off 7 of 14 names had finished (GD LONG 0.40, HAS FLAT 0.30, HBAN FLAT 0.20, …), about USD 0.05 per name, ~160 s per name: about 20 more minutes.
- Do not start it again; do not edit the extract. If it is not running and has no `exit` line, record what is there and ask the owner (a failed name is never retried).

## Next steps, in order
1. Rule 7.6: branch, `git status`, `git log -3` as above; `uv run pytest tests/unit/agents/pods tests/unit/core -q` green.
2. Wait for the run: a Bash `run_in_background` until-loop on `grep -q "exit [0-9]" /tmp/claude-501/s38/calibration-sample-run.txt` (sleep 30 between checks).
3. Copy the run's output into the stage: `cp -R <extract>/Planning/stages/stage-38-pod-framework/artifacts/calibration-sample Planning/stages/stage-38-pod-framework/artifacts/` and the log to `artifacts/calibration-sample-run.txt`. Scan them for the DeepSeek key (`grep -F` with the value from the main checkout's `.env`, never printed) before committing.
4. Run `derive` with the worktree's script (offline, no key): `ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 uv run python Planning/stages/stage-38-pod-framework/artifacts/calibration-sample.py derive`. It writes `summary.json` / `summary.md` (merging the 4 Stage 36 rows). If it fails on a code bug in `derive`, fix the bug only (not the rule) and record that.
5. Apply the pre-registered rule exactly as written (median of non-FLAT convictions rounded up to 0.05; < 8 non-FLAT → ask the owner, use nothing). Record sample, rule, value, cap counts, the 0.55 comparison and the Stage 36 20%/80% bands in `worklog.md` and in `PROGRESS.md › Decisions log`. Set the value in `config/pods/fundamental_ls.yaml` (`open_rules.min_conviction`, replace "CALIBRATION PENDING" with a pointer to the worklog entry) and `FUNDAMENTAL_MIN_CONVICTION` in `src/atlas/core/config.py`; add a test in `tests/unit/core/test_config_pods.py` that the value is the calibrated one. Commit `stage-38 (part 3): calibration sample and threshold`.
6. Task 6: the Fundamental PM agent (`BaseAgent[PMDraft]`, deep tier, no tools; model the code on `src/atlas/agents/director.py`), prompt `src/atlas/agents/prompts/fundamental_pm.j2`, a `FundamentalLSPod(Pod)` whose `_propose` builds the prompt inputs (eligible theses via `eligible_opens`, book, `outlook.sector_tilts`, pod P&L/drawdown, recalled lessons), runs the agent, then `apply_rules`; LLM failure → no new opens, forced exits still made, error recorded (not swallowed). FakeLLM tests per plan task 6 (check how existing agent tests use FakeLLM: `tests/unit/agents/agent_helpers.py`, `tests/unit/agents/thesis/test_director.py`).
7. Task 7: integration test with the Stage 36 recorded theses (`pod_helpers.recorded_thesis`) + synthetic ones, marked `integration`.
8. Task 8: verification per plan (brief Verify, `uv run pytest -q`, `make check`, `make test-integration`), `verification.md`, docs page, `PROGRESS.md`, commit `stage-38: Pod framework & Fundamental L/S pod`, merge to `main` (fast-forward through the Terminal panel; see the memory note), merged-result checks, push, CI by full SHA.

## Open problems / suspicions
- `open_rules.min_conviction` is still 0.55 ("CALIBRATION PENDING") until step 5.
- Not yet decided: where the PM agent's own config lives (`agents.fundamental_pm`: tier, `memory_k`); follow the Director's `AgentsConfig` pattern.
- The PM's recalled lessons and pod P&L inputs: lessons through the memory store as the Director does; P&L from `Pod.pnl()` (flat until Stage 52, stated in the prompt).

## Decisions taken / owed
- Taken (plan): D1–D8; threshold on thesis conviction (D2); FLAT thesis exits a held name (D4b); a held name below the threshold stays (D4c); pod `max_gross` bounded by `limits.max_gross` in the clip, not in config validation (worklog trade-off).
- Owed by the owner: nothing now. If the sample gives < 8 non-FLAT theses, the owner decides.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; commits: `PRE_COMMIT_HOME=$TMPDIR/pre-commit`; push with `allowed_domains: github.com`; CI via `api.github.com`. Sandbox `$TMPDIR` = `/tmp/claude-501`.
- Keep-awake was requested (`session_idle`) by the previous chat while the run goes.
- Memory note `atlas-sandbox-commands.md` has the rest (Terminal panel for the `main` fast-forward).

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `Planning/stages/stage-38-pod-framework/{brief,plan,worklog}.md`, `artifacts/calibration-sample.py`, `src/atlas/agents/pods/*.py`.

## Not yet verified (must be re-run in the new chat before any DONE claim)
Everything for the stage's `DONE`: the full `uv run pytest -q`, `make check`, `make test-integration`, the brief's Verify command, every acceptance criterion.

## Update 2026-12-11 (same chat, after the run finished; the continuation chat had not started yet)
- **Steps 2–5 are DONE** in commit `stage-38 (part 3): calibration sample and threshold` (the commit carrying this update). The run finished `exit 0`: 14/14 theses, USD 0.7326. `derive` → 10 non-FLAT of 18, median 0.40 → **`min_conviction` 0.40** in `config/pods/fundamental_ls.yaml` and `FUNDAMENTAL_MIN_CONVICTION`; test added; worklog, Decisions log (2026-12-11 row) and a Backlog item (long skew) written. Core + pods tests 1186 passed.
- **The continuation chat starts at step 6** (task 6, the PM agent). Rule 7.6 check: HEAD is the part-3 commit, tree clean; `uv run pytest tests/unit/agents/pods tests/unit/core -q` → 1186 passed. Nothing is running in the background any more.
