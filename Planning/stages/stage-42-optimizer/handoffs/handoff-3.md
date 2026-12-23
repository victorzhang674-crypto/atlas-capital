# Hand-off 3 — Stage 42 orchestrator — 2026-12-23 17:13 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17). No review pause for the owner (Rule 9.5.2). Latest owner word, in an earlier chat: "continue" (2026-12-23).
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 3, planning). No code yet.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · `3168274` "stage-42 (part 2): merge main (Rule 9 models: Opus 5.6, Sonnet 5.6)". The branch has no upstream yet. Expected on top: one commit with this file, the draft `plan.md` and a `worklog.md` entry, then the executor's records of the post-merge checks.
- **Role handing off:** orchestrator, "Continue Stage 42 (part 3) — orchestrator" (`local_e5aa6ff0-ae47-475d-8e48-b8c65bf0f6eb`), `claude-opus-5-6` / `xhigh` (confirmed with `get_session`).
- **Why now:** the app compacted this chat at 380,730 tokens (snapshot `precompact-577a6c93-…-20261223T170932Z.json` in the main checkout's `.context-guard/`), so Rule 7.7 applies. The guard assumes compaction at about 538,000 tokens. Two orchestrator chats were in fact compacted at 341,181 and 380,730, so its warnings come too late.

## Reading budget: do not re-read everything
Parts 2 and 3 were both compacted after reading every source and before finishing v2. This file replaces that reading. Read only:
1. `Project.md` (loaded automatically), the head of `PROGRESS.md`, `brief.md` (2 KB), this file, `plan.md` (21 KB, the v2 draft).
2. v1's decisions, tasks and rows, as the skeleton for v2's tasks: `git show 7f65dcc:Planning/stages/stage-42-optimizer/plan.md | sed -n '361,645p'`.
3. Hand-off 1 (11 KB), for the test and task-order detail.
4. Single findings by id, only where the map below is not enough (command in Environment notes).

Skip the research reports and the source files unless one fact is in doubt. Write v2 in pieces, saving each piece.

## Done so far (with evidence)
- **Rule 7.6 checks** passed at the start of this chat, and again after the compaction: no other continuation; git as described above.
- **Read in full before the compaction:** `brief.md`, hand-offs 1 and 2, `plan.md` v1, all 88 findings, all five research reports (the spec/roadmap one included), `config/limits.yaml`, `pyproject.toml`; the relevant parts of the contracts, views, Black-Litterman, risk-model, metrics, `DataView` and config code. Nothing contradicted the decisions of hand-offs 1 and 2.
- **`plan.md`:** v2's header, global constraints and readings R1–R17 are written. They were composed from the full sources, but nobody has proofread them since. Its banner says not to execute it.
- **Finding map** (below): it comes from the compaction summary. I checked its ids, counts and topics against `artifacts/plan-review/review-v1-journal.jsonl`: 23 + 21 + 20 + 24 = 88 (4 blockers, 34 major, 50 minor). I did not re-read each finding's full text after the compaction.
- No test, check or git change was run by this chat.

## Decisions
Hand-offs 1 and 2 stand, as now written in `plan.md` R1–R17. **Where they differ, `plan.md` wins.** New in this part, all open to your change:
1. **Tie-breaker** `_TIE_BREAK` = 1e-6, not hand-off 1's 1e-8, which would be below the solver's 1e-10 gap at real position sizes. `solve_mvo` defaults to 0.0, so closed forms stay exact.
2. **`turnover_offset`:** closing trades of names removed from the problem still count toward turnover.
3. **An old proposal** (older than Black-Litterman's `max_proposal_age_sessions`) holds the names it does not list, shrink-only, instead of closing them.
4. **`KEPT_BOOK`** does not apply exits (the brief: "keep the current book"); the alert names them.
5. **`dust_alert_share`** = 0.25, a new key.
6. **The shared ADV-coverage helper** lives in `quant/metrics/liquidity.py`.
7. **`w0_fund`** is not an input: the caller keeps `w0` = the sum of the pod books, and Stage 52 reconciles it with the ledger.
8. **A slack at or below `_ZERO_TOL`** keeps the true limit, with one retry at `limit + 2M` if the main solve then fails.

**Still to decide in v2:**
- the scaled-Σ test and the report-only realised vol (safety M10, items 5–6);
- how Stage 45 de-grosses below a 0.25 risk scalar (safety m5);
- whether the report exposes a dust-pass count (testability m6);
- how the hypothesis tests are kept out of the mutation run (codebase C13, testability m5).

## Task order and parts for v2
- **Order:** records → dependencies → config → contract → `vol_target.py` → constraints core → `solve_mvo` and closed forms → each constraint family → two-level → vol accuracy → relaxation → dust → hypothesis → timing → builders, package API, docs → smoke → coverage and mutation → verification.
- **P1:** Tasks 0b–5. **P2:** families, two-level, vol. **P3:** relaxation, dust, hypothesis, timing. **P4:** builders, docs, smoke. **P5:** coverage and mutation. **P6:** verification.
- Each part: a fresh executor, one commit, a push, a report. One role session at a time.
- **v1 text that must not be carried over:** `project()`, `effective_target = t·√B`, the k loop, "recalibrate", lower-case status values, single `SAMPLES` / `STAGE_42` entries, Sonnet 5.5, tests 5(e) and 9(b) as written, and "Collisions: none" (OSQP: see R5).

## The 88 findings → decisions (source for v2's "Review of v1 → decisions")
**Codebase**
- M1 B = 0 → R8/R9 (all books empty: no solve, `target_vol` 0). M2 margin across 0 → R4. M3 Σb unchecked → `ValueError`. M4 no date check on weight proposals and books → `LookAheadError` or held. M5 property wrong for kept pods → scope it to solved pods.
- C1 two `SAMPLES`, three exports. C2 three `STAGE_42_*` sets (one per module) and docstring tests. C3 config scanner: exact 4-space keys, flow-style lists, a comment on every `etf_sectors` line, `FrozenMap`. C4 `docs/black-litterman.md`: keep the 13 headings and 11 names, never write "without spillover from the other pods". C5 coverage also of `src/atlas/core` with `--cov-branch`, new lines only. C6 mypy override (`disallow_untyped_defs`, `disallow_incomplete_defs`) for the three modules.
- C7 reuse `exposure_summary`, skip Unclassified, share the ADV rule. C8 one model-age key; age 30 passes, 31 fails. C9 ADV ≤ 0, non-finite or blocked → shrink-only. C10 style subset; `eigh`. C11 mixed proposal, `{}`, `.get`. C12 smoke: real Stat-Arb (about 323 s per cold draft day), assert `state.as_of == day`, Event gross ≤ 0.20, `zero_alpha` only, save `artifacts/smoke_run.py`. C13 mutation without timing and hypothesis tests. C14 tests 5(e) and 9(b) are false as written. C15 upper-case status. C16 log every fallback, set the SCS settings. C17 define `binding_constraints`. C18 unmodelled names in kept pods; `not_proposed`.

**Testability**
- B1 margins, exact zeros, dust loop → R4/R7. B2 zero-width relaxed set → R10 (`+ 2M`).
- M1 task order. M2 dead-band test. M3 closed-form tolerances: compare with the tightened cap, λ_eff > 1e-3, a `loose_limits()` helper. M4 an independent oracle on dense `P·model.cov()`, optimality properties, a strategy valid by construction. M5 analytic Task 9 cases. M6 B = 0, Σb, tiny σ(s). M7 dust re-solve infeasible → `dust_kept`. M8 level-2 oracle by active-set enumeration. M9 counterfactual = the same problem without that family. M10 parts and push cadence.
- m1 `MarketInputs` in `constraints.py`. m2 proposal mapping table (R6). m3 `_run_solver` seam; all solvers failing in phase 1 → `KEPT_BOOK`. m4 record tiny slacks. m5 mutation cost, single-thread env vars, a pre-registered equivalence rule. m6 timing must run the dust and relaxed paths; no caching across calls. m7 smoke: independent oracle, per-pod run 2 (`pod_targets` × (1 + U(−0.2, 0.2))), run 3 with `max_turnover` 4.0, the first snapshot with SPY plus a Backlog row. m8 singular and indefinite F tests. m9 moot (k dropped).

**Maths**
- N1 margins → R4. N2 solver noise → snapping. N3 B = 0 and zero caps. N4 k diverges → dropped. N5 dust inside level 1. N6 Clarabel tolerances and cone form; test (c) ≤ 1e-5. N7 relaxation bookkeeping. N8 one slack per style. N9 Task 9 constructions.
- N10 dead-band condition `|μ − 2λ(Σw)| ≤ κc`. N11 SCS settings. N12 tie-breaker. N13 `eigh`, `cp.multiply`. N14 binding list. N15 same-side attribution. N16 property scope. N17 dust re-solve failure. N18 round-trip cost (`cost_aversion` 2.0). N19 `solve_mvo` arguments. N20 level-2 closed form (`w = s·t_eff/σ(s)`) and wording (Σ_BL changes vol by about τ/2).

**Safety**
- B1 k passes on unused budget → dropped (R8).
- M1 drop reasons → R6. M2 weight-proposal dates. M3 mixed proposals. M4 Σb and duplicate names. M5 a test block for invalid inputs. M6 the acceptance test must fail for an optimiser that always returns 0 or always `KEPT_BOOK`: assert not kept when hard-feasible, and record `event(status)`. M7 dust on scaled sleeves: pre-registered tests, `dust_gross`, a Backlog row for pair structure. M8 per-pod μ for Stage 43. M9 OSQP and SCS settings. M10 risk-model bias. M11 `project()` removed.
- m1 exits are pinned per pod, at level 1 only. m2 report fields for kept pods and `KEPT_BOOK`. m3 weight-pod cap, omitted-name reason. m4 `s_i = 0`; re-apply attribution after Stages 43/44. m5 dated regime state and market inputs; scalar bounds [0.25, 1]. m6 false "infeasible". m7 5(b) tolerance. m8 hedge view when gross binds first. m9 shared ADV helper; sector labels carried in `ConstraintSet`. m10 replace the turnover claim with a measurement; the cap is per call. m11 missing Decisions-log and Backlog rows, "Deviations from brief", update old Backlog items. m12 Stage 43 hedges as fixed holdings; `w0_fund` (decided above).

## Facts already checked in the code
- **Tests that new work touches:** `test_every_config_key_is_written_in_yaml`, `test_every_yaml_key_has_a_comment`, `test_repo_backtest_profile_fully_populated`; `test_portfolio_package.py::test_public_api` (set equality); `test_types_exports.py`; `test_types_roundtrip.py` `SAMPLES` (one per exported model); `tests/unit/test_toolchain.py::TIMING_TESTS` (literal `@pytest.mark.timing\ndef name(`); `tests/unit/test_dependency_floors.py`.
- **Dependencies:** cvxpy is not installed. cvxpy 1.9.4 needs numpy ≥ 2.0, scipy ≥ 1.13, osqp ≥ 1.0, scs ≥ 3.2.4.post1, highspy; the probe resolved clarabel 0.11.1, scs 3.3.2, osqp 1.1.3. The venv has numpy 2.5.4 and scipy 1.18.1.
- **mypy** is strict only on core, risk, accounting and execution; `warn_unused_configs = true`.
- **`PROGRESS.md`:** Decisions log from line 99, Backlog from 416, Handoff notes from 728. The merge moved the Backlog items named in the notes down by about one line.
- **`verification.md`** in this folder still names `claude-sonnet-5-5` for the auditor (copied before the template changed). An executor corrects it to `claude-sonnet-5-6`.

## Current position
Step 3 of hand-off 2, half-way: v2's readings are written; its tasks, record rows and findings section are not. Nothing else is half-way.

## Next steps, in order
1. `get_session` "self" → `claude-opus-5-6` / `xhigh`; then the Rule 7.6 checks. The executor is legitimately working in this checkout.
2. Take the executor's report on the post-merge checks, the push and CI. If it has not arrived, go on: its work does not touch `plan.md`.
3. Finish `plan.md`: proofread R1–R17 against `brief.md`, settle the four open items, write the tasks (P1–P6) with their tests, the Decisions-log and Backlog rows, and "Review of v1 → decisions" for all 88 ids. Replace the banner.
4. Executor, Task 0b: commit v2, add the rows, correct `verification.md`, push. Then P1–P6.
5. Auditor (`claude-sonnet-5-6`, `high`). After `PASS`: `DONE`, the merge into `main`, the merged-result checks and CI (Rule 9.5).

## Open problems, and what is owed to the owner
- **Risk-model bias:** raised with the owner on 2026-12-23, no answer yet; it does not block, so do not ask again unless it starts to. The model under-predicts risk by 6–10% on average (bias 1.856 in 2020). Proposal: a checkpoint after Stage 43 and before Stage 56. v2 needs its Decisions-log row, and the docs and `verification.md` must call ±0.5% in-model accuracy.
- **Context guard:** its assumed compaction point (about 538,000 tokens) is too high for these chats. Outside this stage's scope: a Backlog row for Task 0b, or a word to the owner.
- No failing tests are known. The post-merge suite's result is **not known yet**.

## Role sessions
- **Executor** `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1` ("Stage 42 executor — gate check and setup"), `claude-sonnet-5-6` / `medium`. Its post-merge `uv run pytest -q` and `make check` run is going in the background. It is asked to commit this hand-off, then record the results, push, check CI, and report to the new orchestrator.
- **Auditor:** none yet.
- **Earlier orchestrators,** finished with the task (Rule 7.5): `local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`, `local_c9dfc17f-d2ad-4536-9e17-046d4c2aa144`, and this chat once the next one has started.

## Environment notes
- `uv` commands (executors): `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`. Network git needs `allowed_domains: github.com`, or the owner's Terminal panel.
- The account's usage limit stopped the executor once. Run one role at a time.
- Print chosen findings in full. The arguments are reviewer:id, with reviewers `codebase`, `testability`, `maths`, `safety`:

```bash
python3 - safety:M10 safety:m5 testability:m6 codebase:C13 <<'PY'
import json, sys
R = ["codebase", "testability", "maths", "safety"]; want = set(sys.argv[1:]); sets = []
def walk(o):
    if isinstance(o, str) and '"findings"' in o:
        try: o = json.loads(o)
        except ValueError: return
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "findings" and isinstance(v, list): sets.append(v)
            else: walk(v)
    elif isinstance(o, list):
        for v in o: walk(v)
for line in open("Planning/stages/stage-42-optimizer/artifacts/plan-review/review-v1-journal.jsonl"): walk(json.loads(line))
for r, fs in zip(R, sets):
    for f in fs:
        if f"{r}:{f.get('id')}" in want: print(r, json.dumps(f, indent=1, ensure_ascii=False))
PY
```

## Files to read first
See "Reading budget" above.

## Not yet verified
The post-merge suite and `make check` on `3168274`; everything in v2; all Stage 42 code. The full verification is re-run before any `DONE` claim.
