# Hand-off 4 — Stage 38 — 2026-12-13

- **Original request (owner's words):** "please plan, execute and audit stage 38"; chat 2: "continue, it has been topped up".
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 4 done).
- **Branch / worktree / last commit:** `claude/mystifying-yalow-83a33b` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/mystifying-yalow-83a33b` · the commit "stage-38 (part 4): package API, Task 9 fixture and scenario tests, docs/pods.md, audit A1, round-1 checks, hand-off 4" (parent `4e41571`).
- **Why a hand-off:** the context guard reached 60% after the audit fix (Rule 7).

## Done so far (with evidence; details in [worklog.md](../worklog.md) "Chat 4")
- Parts 1–3: gate, plan, calibration (threshold 0.40), Tasks 2–8 (hand-offs 1–3).
- Part 4 (chat 4):
  - package API `src/atlas/agents/pods/__init__.py` (24 names) + `tests/unit/agents/pods/test_pods_package.py` (public API, docstrings, the docs page), red then green;
  - Task 9: `tests/integration/test_fundamental_pod_fixture.py` (5, `integration`: recorded AAPL/JPM/XOM theses on a lake merged from the three Director slices, pod from the shipped config through `build_pods`; with the configured 0.40 AAPL and XOM open, JPM FLAT does not; at 0.55 only AAPL) and `tests/unit/agents/pods/test_fundamental_scenarios.py` (SHORT at/above/below, INVALIDATED/EXPIRED/CLOSED held, FLAT, pairing, mixed book, open age, unknown name); sabotage runs show they fail on five injected faults (`artifacts/task9-sabotage.txt`); plan.md Task 9 ticked;
  - `docs/pods.md` (tested by `test_the_pods_page_explains_the_stage`);
  - round-1 checks on the pre-audit code, all exit 0 (`artifacts/round1-pre-audit/`): pods 183 passed; `uv run pytest -q` 8490 passed, 92 deselected; `make check` clean, 8487 + 3 timing passed; `make test-integration` 53 passed, 15 skipped; coverage 99%;
  - self-audit A1–A4 in the worklog: **A1 fixed** test-first (`decide` clips a `low_quality` PM rationale to `rationale_max_chars`); A2 (sectors are today's: recorded in docs), A3 (pairing ranks a weaker pair first: the brief's design), A4 (Stage 41 must clip |μ|: Backlog);
  - coverage gaps closed: coverage of `src/atlas/agents/pods` **100%**; `tests/unit/agents/pods` **189 passed**; `ruff check .`, `ruff format --check .`, `mypy src/atlas` clean (all in this chat, after the fix).

## Current position
plan.md Task 10: the round-1 checks and the self-audit are done; the A1 fix changed `src/atlas/agents/pods/fundamental_ls.py`, so **every final check must be re-run on the committed code**. The mutation run has not started.

## Next steps, in order
1. **Rule 7.6**: branch, clean `git status`, `git log -3`, CI on HEAD's full SHA (`curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>`, `allowed_domains: api.github.com`; also note the result of run 49065680649 on `4e41571`, which was in progress at chat 4's start). Re-run `uv run pytest tests/unit/agents/pods -q` (189 expected). Request keep-awake (`mcp__ccd_host__request_keep_awake`, `session_idle`): chat 4's serial suite took 68 min.
2. **Mutation** on `src/atlas/agents/pods/` (all five modules), Stage 37 recipe, scripts ready in `artifacts/mutation/` (`run.sh`, `classify.sh`, `mutmut-setup.cfg`):
   - copy: `C=$TMPDIR/s38/mutcopy; rm -rf $C; mkdir -p $C; rsync -a --exclude __pycache__ --exclude .hypothesis src config docs tests pyproject.toml $C/; cp artifacts/mutation/mutmut-setup.cfg $C/setup.cfg`; record `git rev-parse HEAD` in `artifacts/mutation/mutated-commit.txt` and check `git status --short src config` is empty first;
   - mutmut lib: `$TMPDIR/s38/mutlib` (mutmut 3.8.1, setproctitle, junit-xml, toml, libcst 1.9.0, installed `--no-deps`; verified `from mutmut.__main__ import cli` imports). If it is gone: `uv pip install --python .venv/bin/python --no-deps --target $TMPDIR/s38/mutlib mutmut==3.8.1 setproctitle junit-xml toml libcst` with `allowed_domains: pypi.org, files.pythonhosted.org`;
   - run `W=$PWD bash artifacts/mutation/run.sh $PWD/Planning/stages/stage-38-pod-framework/artifacts/mutation/mutmut-run.txt` in the background (`run_in_background`); then classify "suspicious" (SIGTRAP on this Mac) and survivors in plain processes with `classify.sh` (validate on one killed + one survivor first); read survivor diffs (`from mutmut.mutation.diff_apply import get_diff_for_mutant`, inside the copy); write tests for killable survivors (test-first discipline: they fail on the mutant), classify the rest as equivalent with reasons; `artifacts/mutation/mutation-summary.md` like Stage 37's. Never run the full suite or edit `src/`/`tests/` while mutmut runs.
3. **Final checks on the final code** (after any mutation-driven tests): `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 Planning/stages/stage-38-pod-framework/artifacts/task10-checks.sh $PWD/Planning/stages/stage-38-pod-framework/artifacts` in the background (brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage; each to its own file with `exit N`); watch with Monitor re-armed every 30 min. Do not edit src/tests/docs/config while it runs.
4. **Records**: `verification.md` (ALL CRITERIA VERIFIED; criteria evidence: "proposals always satisfy the mandate" = hypothesis property `test_pod_mandate.py` + `mandate_violations` asserts in `test_fundamental_pod.py`, `test_fundamental_scenarios.py`, the fixture test; "invalidated theses always exit" = `test_fls_rules.py::test_a_held_name_whose_thesis_finished_is_a_forced_exit`, `test_fundamental_pod.py::test_an_invalidated_held_thesis_exits_whatever_the_pm_says`, `test_fundamental_scenarios.py::test_an_invalidated_held_short_exits_whatever_the_pm_does` / `test_every_finished_thesis_closes_its_position`; "offline tests pass" = brief Verify + full suite); `PROGRESS.md` (current stage line, stages done 38/66, handoff note with the evidence block, link to verification.md; Decisions log if needed); Backlog lines: Stages 39/40 set their pods' mandates (YAMLs carry permissive defaults); `max_gross` binds target weights only — view pods' gross at sizing (41/43); Stage 41 applies pod trust, not the Director's again; Stage 41 must clip |μ| (A4 numbers in the worklog); brief text "min conviction to open (0.55)" left as written, config 0.40 (D11); plan.md Task 10 boxes.
5. **Git (Rule 6A)**: review staged diff; commit `stage-38: Pod framework & Fundamental L/S pod`; `git merge-base --is-ancestor main HEAD` (if false, merge `main` into the branch first and re-check); fast-forward `main` from the owner's Terminal panel (`run_in_terminal`, cwd = the worktree: `git -C ~/Projects/atlas-capital merge --ff-only claude/mystifying-yalow-83a33b`); merged-result checks (a fast-forward makes `main` the branch tip: the final checks of step 3 cover it if nothing else changed — still re-run `uv run pytest -q` and `make check` on the merged result per Rule 6A.3, or run them on the identical tip and say so); push `main` and the branch (`git push origin main claude/mystifying-yalow-83a33b`, `allowed_domains: github.com`); CI on both SHAs via the API; record hashes and CI in `worklog.md`.

## Open problems / suspicions
- None failing. The slow serial suite (68 min vs 13 min at the gate) was the machine, not the code (every test passed).
- `artifacts/round1-pre-audit/` is evidence for the pre-audit code only; `verification.md` must quote the final run.

## Decisions taken / owed
- Taken (chat 4): A1 fix; A2 recorded (no PIT sectors exist); A3 kept (brief design); A4 to Stage 41's Backlog. Nothing owed by the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; commits also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Never `cd` into a package or stage folder in a Bash call. `uv run pytest`, never `python -m pytest` (except the mutmut classify script, inside the copy).
- Background jobs: `run_in_background`; watch with Monitor (30 min max, re-arm).

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md` (Task 10), `worklog.md` (Chat 4), `artifacts/mutation/*.sh`, Stage 37's `artifacts/mutation/mutation-summary.md` (format).

## Not yet verified (re-run before any claim)
On the final code: the full suite, `make check`, `make test-integration`, coverage, mutation. Verified in chat 4 on the final code: `tests/unit/agents/pods` 189 passed, the fixture test (in the coverage run, 194 passed with it), ruff, format, mypy.
