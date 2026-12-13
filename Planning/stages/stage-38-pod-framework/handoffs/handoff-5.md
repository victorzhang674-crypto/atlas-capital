# Hand-off 5 — Stage 38 Pod framework & Fundamental L/S pod — 2026-12-13

- **Original request (owner's words):** "please plan, execute and audit stage 38" (chat 2: "continue, it has been topped up").
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 5 → part 6).
- **Branch / worktree / last commit:** `claude/mystifying-yalow-83a33b` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/mystifying-yalow-83a33b` · the `stage-38 (part 5): …` commit that carries this file (parent `fb143d6`).

## Done so far (with evidence)
- Parts 1–4: see [handoff-4.md](handoff-4.md) and the worklog. Code and docs are complete; the self-audit is done (A1 fixed, A2–A4 recorded); pods coverage is 100%.
- Part 5 (this chat, worklog "Chat 5"):
  - **Mutation run** on `src/atlas/agents/pods/` at `fb143d6`: 1566 mutants: 1386 killed, 0 timeout, 113 survived, 67 suspicious.
  - **Round 1:** the 67 suspicious mutants against the old tests, in plain processes: 9 killed, 58 survive.
  - **Round 2:** the 113 survivors against the new tests: 93 killed, 20 survive (all judged equivalent; see the list below).
  - **New survivor tests** in 6 pod test files; `src/` unchanged. `uv run pytest tests/unit/agents/pods -q -p no:randomly` → **213 passed** (re-run in this chat after the compaction). `ruff check` and `ruff format --check` on `tests/unit/agents/pods` are clean.

## Current position
- plan.md Task 10, first box (checks, coverage, mutation): the mutation part is half done. **Round 3 has not been run.**
- The mutant copy `$TMPDIR/s38/mutcopy/mutants/` (= `/tmp/claude-501/s38/mutcopy/mutants`) already holds the new tests. rounds.sh copied them in before round 2, and they are identical to the committed tests.
- If `$TMPDIR` was cleared, rebuild the copy as in the worklog (tar of `src config docs tests pyproject.toml` from `fb143d6`, `setup.cfg` = `mutmut-setup.cfg`, then `mutmut run`). The [run.sh](../artifacts/mutation/run.sh) notes say how. Check it first with `ls $TMPDIR/s38/mutcopy/mutants`.

## Next steps, in order
1. **Round 3:** run the 58 mutants of [round3-list.txt](../artifacts/mutation/round3-list.txt) against the new tests. Run it in the background (about 25–30 min at 4 in parallel):
   `W=$PWD bash Planning/stages/stage-38-pod-framework/artifacts/mutation/classify.sh Planning/stages/stage-38-pod-framework/artifacts/mutation/round3-list.txt Planning/stages/stage-38-pod-framework/artifacts/mutation/classify-3.txt`
   - First, re-check that the copy's tests match the worktree: `diff -rq -x __pycache__ tests/unit/agents/pods $TMPDIR/s38/mutcopy/mutants/tests/unit/agents/pods`.
   - Most of the 58 are in `pm_evidence` (25), `FundamentalPM.prompt_inputs` (13), `build_slate` (6), `_thesis_text` (6), `FundamentalPM.prepare` (3) and `outlook_of` (2). Read their diffs in [survivor-diffs.txt](../artifacts/mutation/survivor-diffs.txt).
   - For each mutant still surviving: write a test that fails on it first. Copy the tests into the mutant copy, then re-run only those mutants as a round 4 (`classify-4.txt`). Document the truly equivalent ones.
2. **Write `artifacts/mutation/mutation-summary.md`** in the Stage 37 format: Setup; History (the mutmut run, the duplicate-chat incident and the tar rebuild, the stopped partial round, rounds 1–3/4); Final count table (killed by mutmut / timeout / killed by new tests / detected % / equivalent); Equivalent-mutants table (function | mutants | why); Tests added. The 20 equivalents so far, with their reasons:
   - mandate `_side_allowed` #4/#7/#8 and `_side_name` #5: side 0 is always allowed and never named.
   - `apply_mandate` #99 (`excess >= 0`): `order[:0]` drops nothing.
   - `_desc` #3 (terminator 1 vs 0): both sort above every `-ord` value.
   - `PodBook.empty` #6 (weights omitted): the same default.
   - `propose_report` #53/#54/#55 (`model_dump(mode=None / "XXjsonXX" / "JSON")`): the audit's JSON encoder (`default=_encode`) writes the same JSON.
   - `select_opens` #17/#22/#23: a candidate's side is always ±1.
   - `select_opens` #26/#29: `strict=None` or omitted equals False (the zipped lists are equal length).
   - `select_opens` #59/#62: rank constant 2 for 1 keeps the order.
   - `select_opens` #64: `sort(key=None)` never compares past the first three elements, which are unique.
   - `FundamentalLSPod._age` #1 (`written > day`): `sessions(day+1, day)` is empty, so 0.
   - `fundamental_ls_factory` #19 (`TradingCalendar(config=None)`): the calendar config differs only in its start/end bounds, which no decision date reaches (Stage 37 precedent).

   Verify each reason against its diff before writing it down.
3. **Final checks** on the final code, in the background, with nothing edited in `src/`, `tests/`, `docs/` or `config/` while they run:
   `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 Planning/stages/stage-38-pod-framework/artifacts/task10-checks.sh $PWD/Planning/stages/stage-38-pod-framework/artifacts`
   - It runs verify-pods, `uv run pytest -q`, `make check`, `make test-integration` and coverage, in that order. Each writes `artifacts/<name>.txt` with exit and seconds lines. The full suite took 68 min last time; request keep-awake.
   - Coverage must stay 100% for `src/atlas/agents/pods`.
4. **Records:**
   - `verification.md`: ALL CRITERIA VERIFIED, with evidence per criterion.
     - "Proposals satisfy the mandate": the hypothesis property in `test_pod_mandate.py`, plus the `mandate_violations` asserts in `test_fundamental_pod.py`, `test_fundamental_scenarios.py` and the fixture test.
     - "Invalidated theses always exit": `test_fls_rules.py::test_a_held_name_whose_thesis_finished_is_a_forced_exit`, `test_fundamental_pod.py::test_an_invalidated_held_thesis_exits_whatever_the_pm_says`, `test_fundamental_scenarios.py::test_an_invalidated_held_short_exits_whatever_the_pm_does` and `::test_every_finished_thesis_closes_its_position`.
     - "Offline tests pass": the brief's Verify command plus the full suite.
   - `PROGRESS.md`: line 7 status DONE; line 8 "Stages done: 38 / 66"; a handoff note with the evidence block and a link to verification.md.
   - Backlog lines:
     - Stages 39/40 set their pods' mandates (the YAMLs carry permissive defaults).
     - `max_gross` binds target weights only; the view pods' gross is handled at sizing (Stages 41/43).
     - Stage 41 applies pod trust, not the Director's again.
     - Stage 41 must clip |μ| (the A4 numbers in the worklog).
     - The brief's "min conviction to open (0.55)" stays as written while the config uses 0.40 (D11).
   - Tick the four plan.md Task 10 boxes (line ~224). Add the worklog entry.
5. **Rule 6A git:**
   - Commit `stage-38: Pod framework & Fundamental L/S pod` after reviewing the staged diff.
   - Check `git merge-base --is-ancestor main HEAD`.
   - Fast-forward main from the owner's Terminal panel (`run_in_terminal`, cwd = the worktree): `git -C ~/Projects/atlas-capital merge --ff-only claude/mystifying-yalow-83a33b`.
   - Run the merged-result checks: `uv run pytest -q` and `make check`. On a fast-forward main = HEAD, so the final checks' tree is the same; record that.
   - `git push origin main claude/mystifying-yalow-83a33b`; confirm `git status -sb` is level.
   - Confirm CI green on both SHAs (`allowed_domains: api.github.com`; pushes need `github.com`).
   - Record the hashes in worklog.md.

## Open problems / suspicions
- None in the code. The 58 round-3 mutants are expected to be mostly killed by the new tests: `test_the_pm_gets_the_pods_pnl_the_outlook_the_lessons_and_the_run` and the tilt-slug test cover prompt inputs and evidence. Any that survive need tests.

## Decisions taken / owed
- Taken this chat: survivors were classified in plain processes. Mutants that mutmut's forked run marked survived are not re-run against the old tests, since they already survived those; they are run against the new tests only.
- Nothing is owed to the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`. For commits also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Never `cd` into the stage folder in Bash. Run long jobs with `run_in_background`.
- mutmut lib: `$TMPDIR/s38/mutlib`. classify.sh uses `$W/.venv/bin/python` with `PYTHONPATH=mutants/src:mutlib`.
- The git stash is shared: never use a bare `git stash`. A duplicate "part 5" chat (`local_1b2b3c03…`) exists and has stopped; only one chat works on Stage 38.

## Files to read first
Project.md, Planning/PROGRESS.md, this file, brief.md, plan.md (Task 10), worklog.md (Chats 4–5), artifacts/mutation/survivor-diffs.txt, the Stage 37 `mutation-summary.md` (format).

## Not yet verified (re-run in the new chat before any DONE claim)
- Round 3 mutation results.
- The full suite, `make check`, `make test-integration` and coverage on the final code. Round 1 of the Task 10 checks predates the audit fixes and the new tests.
- CI on the part 5 commit.
