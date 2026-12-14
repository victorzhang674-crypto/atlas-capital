# Hand-off 6 — Stage 39 — 2026-12-13
- Original request (owner's words): "please plan, execute and audit stage 39."
- Stage / status: 39 — Systematic & Stat-Arb pods — IN PROGRESS (part 6 done; continue as part 7)
- Branch / worktree / last commit: `claude/eloquent-nash-85e90f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/eloquent-nash-85e90f` · the commit "stage-39 (part 6): mutation run, survivor tests" (check `git log -1`)
- Written by: Claude Code session 3efa9fa7-659b-43df-8b7f-ded346e1db5a (parts 5–6), which continued hand-offs 4 and 5.
- Continued by: (filled in by the chat that starts the continuation)
- Done so far (evidence in `worklog.md` "Chat 5"): CI of `e4130f6` and `63d3142` success; coverage 100% (`artifacts/coverage.txt`); smoke run on the final source ALL CHECKS OK; mutation run (1,804 killed, 12 timeout, 252 survived, 0 suspicious); triage of the 252 (`artifacts/mutation/triage-part6.md`); 41 new tests (`tests/unit/agents/pods/test_systematic_edges.py`, `test_statarb_edges.py`) pass.
- Current position: plan.md Task 10, mutation step: the survivors' re-run against the new tests is not done.
- Next steps, in order:
  1. Rule 7.6 checks. CI of the part-6 commit by full SHA (curl, `allowed_domains: api.github.com`).
  2. Copy the two new test files into the mutant copy (`cp tests/unit/agents/pods/test_*_edges.py /tmp/claude-501/s39/mutcopy/mutants/tests/unit/agents/pods/`; check `diff -rq tests/unit/agents/pods /tmp/claude-501/s39/mutcopy/mutants/tests/unit/agents/pods`), then re-run all 252 survivors in plain processes: `W=$PWD COPY=/tmp/claude-501/s39/mutcopy MUTLIB=/tmp/claude-501/s38/mutlib bash Planning/stages/stage-39-quant-pods/artifacts/mutation/classify.sh <absolute list> <absolute out>` with the list `grep -E ': survived$' artifacts/mutation/mutmut-run.txt.results | sed -E 's/^ *//; s/: survived$//'` (in the background; ~252 × the pods tests with `-x`: consider `TESTS=` the two edges files plus the files the mutant's function is tested in, or the whole `tests/unit/agents/pods`). Validate classify.sh first on one killed and one survivor.
  3. Every "killable" in the triage must exit 1. A killable that survives: read its diff again, fix the test (test-first rules: the test must pass on the real source). Every "equivalent" must exit 0; an equivalent that is killed was not equivalent: note it. Decide the three calendar-config mutants (kill with a narrower calendar if feasible, else "equivalent in the supported range" with the reason).
  4. Write `artifacts/mutation/mutation-summary.md` (Stage 38 format: setup, history, final count, the equivalent table with reasons, tests added).
  5. Hand-off 4 steps 5 and 6: final checks (brief Verify, `uv run pytest -q`, `make check`, `make test-integration`), `verification.md`, `PROGRESS.md` (DONE, evidence, Decisions log, Backlog), plan.md ticks (Tasks 8–10), commit `stage-39: Systematic & Stat-Arb pods`, merge into `main`, merged-result checks, push, CI.
- Open problems / failing tests / suspicions: none failing. No production defect found by the triage (all test gaps).
- Decisions: as hand-off 4; none owed to the owner.
- Environment notes: as hand-off 4. The mutant copy `/tmp/claude-501/s39/mutcopy` holds `mutants/` from the run (do not delete it: the re-run needs it). mutmut lib `/tmp/claude-501/s38/mutlib`.
- Files to read first: Project.md, Planning/PROGRESS.md, handoff-4.md, this file, worklog.md (Chat 5), artifacts/mutation/triage-part6.md, Stage 38's artifacts/mutation/mutation-summary.md (format).
- Not yet verified: the survivors' re-run, the Verify command, full suite, `make check`, `make test-integration`, merged-result checks, CI of the final commits.
