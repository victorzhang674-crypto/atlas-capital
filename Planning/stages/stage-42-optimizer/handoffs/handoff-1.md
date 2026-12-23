# Hand-off 1 — Stage 42 orchestrator — 2026-12-23 ~15:45 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17). No review pause for the owner (Rule 9.5.2).
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 1, planning). No code yet.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · `f152966` "stage-42 (part 1): gate check, stage folder", not pushed. `main` = `origin/main` (local ref) = `bdf572d`. Expected on top: one commit holding this file, `plan.md` (v1) and `artifacts/plan-review/`.
- **Role handing off:** orchestrator, chat "Stage 42 plan and audit" (`local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`).
- **Why now:**
  - The context guard said HAND OFF NOW (493k tokens, 92% of the compaction point).
  - **Model mismatch.** After an interruption between 2026-12-17 and 2026-12-23, `get_session` "self" reported `claude-opus-5-6` / `xhigh`. Rule 9 names `claude-opus-5-5`. The owner has not approved a substitute (Rule 9.2.6), so this chat did no further planning. It wrote this file and restored v1. The continuation must run on `claude-opus-5-5` / `xhigh`: it is started with both set explicitly, because leaving them out would inherit 5.6.
  - The working decisions below were reached on 2026-12-17, while the chat ran on 5.5. v2 was not written.

## Done so far (with evidence)
- **Gate (Task 0):** `uv run pytest -q` on `bdf572d` → 9440 passed, 92 deselected, exit 0, 1138.68 s (`artifacts/gate-pytest-bdf572d.txt`). The orchestrator read the output and confirmed the gate. CI on `bdf572d`: main run 50084900074 and branch run 50084831200, both success.
- **Stage folder** created, `PROGRESS.md` `IN PROGRESS`, first worklog entry (`f152966`).
- **Research** (five read-only reports: spec/roadmap, config, risk model, contracts/pods, cvxpy probe) and **review of v1** (four reviewers: codebase, testability, maths, safety): 4 blockers, 34 major, 50 minor. Raw text in `artifacts/plan-review/`, once the executor has copied it.
- **Correction owed to the owner's picture:** the chat said "3 blockers … all confirmed by their own probes". The right figures are 4 blockers and 34 major, and only some findings were checked numerically.

## Current position
Plan v1 (`plan.md`) is written and reviewed. Next is v2: v1 plus the decisions below, plus a "Review of v1 → decisions" section covering all 88 findings. These are working decisions, not yet Decisions-log rows. The continuing orchestrator owns them, and should check them against the raw findings and change any that do not hold.

Finding ids: `C` = codebase, `T` = testability, `N` = maths, `S` = safety (for example `S:B1`).

### Numerical contract (T:B1, N1, C:M2, N2, N6, N11, N13)
- Pinned names (exits, unmodelled, outside supp(s), dust) are not cvxpy variables. They are written as exact 0.0.
- `_MARGIN` (1e-6) applies only to risk-cap limits and never crosses 0: `ub' = max(ub − M, 0)`, `lb' = min(lb + M, 0)`. A band that would invert is not tightened. The vol margin is relative. The netting box, sign, shrink-only and pins are exact.
- After each accepted solve: clip to the exact box, snap `|w| ≤ _ZERO_TOL` (1e-9) to 0 and near-`w0` (level 1) or near-`s` (level 2) to that value, then post-check at the true limits. "Non-empty" means gross > `_ZERO_TOL`.
- Solver settings are module constants. Clarabel: `tol_gap_abs = tol_gap_rel = tol_feas = 1e-10`. SCS: `eps_abs = eps_rel = 1e-9`, `max_iters` 1e5 (the kwarg `eps` is ignored).
- Write the cap as scalar `cp.norm(...) <= cap_used`; then `λ_eff = dual / (2·cap_used)`, and 0 when the cap is slack. Use `cp.multiply` for elementwise products.
- `factor_form` uses an `eigh` square root with small negatives clipped, and `DataError` for an indefinite F. Style families = the model's factors that are in `STYLE_NAMES`.
- A fixed tie-breaker `1e-8·‖w − w0‖²` makes level 1 unique when the vol cap is slack (N12, S:m8, T:M3).
- `solve_mvo` takes exactly one of `risk_aversion` and `vol_cap`; otherwise `ValueError` (N19).

### Solvers (S:M9, S:m6, T:m3, C16)
- **OSQP stays**, because the brief says "Clarabel/OSQP with fallback" and a plan cannot override the brief (Rule 3). Chain `[CLARABEL, SCS, OSQP]`. OSQP cannot solve the cone, so it runs last on a QP form: λ bisection at level 1 to within 0.5% below the cap; at level 2, the tracking-error QP without the vol cap, then scaling toward 0, then the post-check.
- Phase-1 problems use the conic solvers only. If all fail: `KEPT_BOOK`.
- `infeasible` counts as a solver failure when a known point (w = 0 or w0) passes every constraint.
- Every solve goes through one seam, `_run_solver(problem, solver) -> status`, which tests patch. Each fallback logs `optimizer.solver_failed` and is listed in the report.

### Budgets and vol target (S:B1, N4, C:M1, C:M3, T:M6, N3, S:M4)
- **Drop the budget scale k.** It passed unused budget to other pods, against the brief's "within the pod's risk budget", and its fixed-point loop could diverge.
- Each pod is capped at `σ_p = √b_p·t`. Fund cap at level 2: `t_eff = √(Σ_p min(σ(w_p), σ_p)²) ≤ t`. There is no scale-up; a shortfall is reported.
- `Σ b_p ≤ 1 + 1e-9` and unique pod names, else `ValueError`. `b_p = 0`: no solve, empty book. All books empty: skip level 2, `OPTIMAL`, `target_vol` 0 (contract `≥ 0`, `≤ fund_target_vol`).

### What each pod does (S:M1, S:M2, S:M3, C:M4, C11, C18, T:m2)
- **By drop reason, whether or not the pod is `prior_only`:** `expired`, `zero_confidence`, `negligible_confidence` → close. `stale` and the data reasons (`not_in_universe`, `no_sector`, `no_sector_peers`) → hold shrink-only with μ = 0.
- **Held pods** (no proposal, no usable view, stale weights, mixed views and weights, exits only): held names shrink-only with μ = 0, explicit exits applied, an alert where something is wrong. Only a pod whose solve failed keeps its book exactly.
- A held name missing from a non-empty proposal is closed (`not_proposed`). Unmodelled names are closed in every pod. `target_weights == {}` is a weight pod going flat.
- Proposals and books dated after `as_of` → `LookAheadError`. A weight proposal older than a new key (default 0 sessions, same day only) → held, with an alert.
- **To scrutinise:** an empty view proposal is treated as "no information" (held), following Backlog ~722, although the `PodProposal` contract would close it.

### Netting, dust, relaxation (S:M11, N5, N8, N7, T:B2, T:M7, N17, N14, N15)
- `project()` is removed (Stage 44's code, Rule 4.3). Level 2 is a private shrink-only tracking-error projection.
- Dust is dropped and re-solved inside level 1 for view pods, so the vol cap binds again, and once more after netting. If a dust re-solve fails, keep the last accepted book, list `dust_kept`, and alert.
- Report `dust_gross` per pod, with an alert above a configured share (S:M7).
- Relaxation is one lexicographic pass from the most important soft family to the least, with **one slack per style**. `relaxed_to = limit + s* + 2M`; the solver gets `relaxed_to − M`; the post-check uses `relaxed_to`; every slack above `_ZERO_TOL` is recorded (`turnover`, `style:<name>`).
- Attribution: same-side pods share the cut, opposite-side pods keep their weight, and `s_i = 0` leaves every pod unchanged.
- `binding_constraints` lists risk-cap families only, plus `pod_gross:<pod>` and `pod_vol:<pod>`.

### Other decisions
- `cost_aversion` 2.0 (round trip, N18). Costs stop trades below their *risk-adjusted* marginal alpha (reword R3/R5).
- Reuse BL's `max_model_age_sessions` key and its session counting (C8). Share the ADV coverage rule with `liquidity_from_view`; ADV ≤ 0 or non-finite is unusable (C7, C9).
- `MarketInputs` lives in `constraints.py`, carries `as_of`, and is checked (T:m1, S:m5). A regime state must be dated `as_of`.
- `OptimizerResult` carries each pod's μ and horizons for Stage 43 (S:M8). The report adds `model_as_of`, `model_age_sessions`, pod status and solver attempts. Status values are upper case (C15).
- **Risk-model bias (S:M10):** stays out of the code. It needs a Decisions-log row and must be **raised with the owner**; proposed home: a checkpoint after Stage 43, not Stage 54. Docs and `verification.md` must say ±0.5% is in-model accuracy.

### Tests and task order
- Order: constraints core → `solve_mvo` → families → two-level → vol accuracy → relaxation → dust → hypothesis → timing → builders/docs → smoke → coverage/mutation → verification (T:M1).
- The acceptance test uses an independent numpy oracle, not `check_constraints`, and must fail for an optimiser that always returns 0 or `KEPT_BOOK` (T:M4, S:M6).
- Use the reviewers' analytic constructions for Task 9 (T:M5, N9), the closed forms for level 2 (N20), the per-family counterfactual (T:M9), and the restated dead-band test (T:M2, N10). Add an invalid-inputs block (S:M5).
- Suggested parts, each a fresh executor with one commit, push and report: P1 Tasks 0b–5; P2 families, two-level, vol; P3 relaxation, dust, hypothesis, timing; P4 builders, docs, smoke; P5 coverage and mutation; P6 verification (T:M10).

## Next steps, in order
1. Confirm `get_session` "self" is `claude-opus-5-5` / `xhigh`. If not, stop and ask the owner (Rule 9.2). Then do the Rule 7.6 checks.
2. Read `plan.md` (v1), this file and `artifacts/plan-review/`. Write v2 into `plan.md`.
3. Start or message an executor (`claude-sonnet-5-5`, `medium`) for Task 0b: commit v2, add the Decisions-log rows, push the branch. Then part P1.
4. Run the parts, then the auditor (`claude-sonnet-5-5`, `high`), then DONE, merge, CI (Rule 9.5).

## Open problems, and what is owed to the owner
- The model question: the owner may prefer to approve Opus 5.6 for the orchestrator. That needs their word in chat and a Decisions-log row.
- The risk-model bias item above.
- No failing tests are known.

## Role sessions
- Executor `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1` ("Stage 42 executor — gate check and setup"), `claude-sonnet-5-5` / `medium`, idle after Task 0 and the commit of this file. No auditor yet.

## Environment notes
- `.venv` exists (`uv sync` done 2026-12-17; no cvxpy yet). Use `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`. `$TMPDIR` was cleaned since 2026-12-17, so the uv cache may be gone.
- Probe facts: cvxpy 1.9.4 (ships `py.typed`), clarabel 0.11.1, scs 3.3.2, osqp 1.1.3. A 500-name factor-form solve takes about 0.04 s.
- The account's 5-hour usage limit stopped the executor once, on 2026-12-17. Run one role at a time.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `brief.md`, this file, `plan.md` (v1), `artifacts/plan-review/`, `worklog.md`.

## Not yet verified
Everything in v2, and all Stage 42 code. The gate result is evidence for starting only; the full suite is re-run before any `DONE` claim.
