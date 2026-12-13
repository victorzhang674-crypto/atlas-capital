# Hand-off 3 — Stage 38 — 2026-12-12

- **Original request (owner's words):** "please plan, execute and audit stage 38"; chat 2: "continue, it has been topped up".
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 3 done).
- **Branch / worktree / last commit:** `claude/mystifying-yalow-83a33b` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/mystifying-yalow-83a33b` · the commit "stage-38 (part 3): Tasks 2-8 test-first (contract, config, pod base, mandate, registry, Fundamental L/S rules and PM), hand-off 3" (parent `9841871`).
- **Why a hand-off:** the context guard reached 60% after Task 8 (Rule 7).

## Done so far (with evidence)
- Parts 1–2: gate (8307 passed on `9b9d28b`), plan, calibration run → threshold **0.40** (see hand-off 2, worklog).
- Part 3 (chat 3), see [worklog.md](../worklog.md) "Chat 3": Tasks 2–8 test-first, each run red first. `uv run pytest tests/unit/agents/pods -q` → **157 passed**; with `tests/unit/core` 1261 passed; `ruff check src tests`, `ruff format --check .`, `mypy src/atlas` clean. plan.md Tasks 1–8 ticked.
- Code: `src/atlas/core/types/portfolio.py` (exits + validator), `src/atlas/core/config.py` (`PodMandate`, `PodPMConfig` 0.40, `PodConfig.mandate/pm`, defaults), `config/pods/*.yaml` (mandate blocks; `pm` for fundamental_ls, `pm: null` for the others), `src/atlas/agents/pods/{__init__,base,mandate,registry,fundamental_ls}.py`, `src/atlas/agents/prompts/pod_fundamental_ls.j2`. Tests: `tests/unit/agents/pods/{conftest,pod_world,pm_helpers,test_pod_contract,test_pod_config,test_pod_base,test_pod_mandate,test_pod_registry,test_fls_rules,test_fundamental_pm,test_fundamental_pod}.py`.

## Current position
Plan Task 9 is next (nothing of it written). `src/atlas/agents/pods/__init__.py` holds only a docstring (no public API yet).

## Next steps, in order
1. **Rule 7.6**: branch, clean `git status`, `git log -3`, CI on HEAD's full SHA via `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>` (`allowed_domains: api.github.com`). Re-run `uv run pytest tests/unit/agents/pods -q` (157 expected).
2. **Package API**: `src/atlas/agents/pods/__init__.py` re-exports (Pod, PodBook, PodContext, PodPnL, PodPnLTracker, ProposalReport, OutlookLike, outlook_of, proposal_id_for; Clip, MandateResult, MandateRule, apply_mandate, mandate_violations; PodFactory, PodRegistry, build_pods, default_factories; FundamentalLSPod, FundamentalPM, PMDraft, PMDecision, PMAction, fundamental_ls_factory) + `tests/unit/agents/pods/test_pods_package.py::test_public_api` (look at `tests/unit/agents/test_agents_package.py` for the pattern). Test first.
3. **Task 9** (plan.md Task 9, brief Task 3 + note 2):
   - `tests/integration/test_fundamental_pod_fixture.py` (`@pytest.mark.integration`): the recorded Stage 36 theses (AAPL LONG 0.55, JPM FLAT 0.25, XOM LONG 0.45) from the fixture bundles (find them: `grep -rn "AAPL" tests/integration/*director* tests/fixtures` or the Stage 36 worklog "fixture bundles"; they are recorded `InvestmentThesis` JSON in the replay bundles) published into a `ThesisRegistry`, a `PodContext` on a pod world lake that has AAPL/JPM/XOM in the universe (`pod_world.build_pod_world`, sectors given), a FakeLLM PM that OPENs every candidate → with the configured 0.40 (read `AtlasConfig().pods["fundamental_ls"].pm.min_conviction_open`, do not hard-code) AAPL and XOM open, JPM does not (ineligible "thesis is FLAT"); `mandate_violations(...) == ()`.
   - `tests/unit/agents/pods/test_fundamental_scenarios.py` through the whole pod (`pm_helpers.fls_pod`): a SHORT above and below the threshold; an INVALIDATED SHORT that is held (exits whatever the PM says); a FLAT thesis (opens nothing; held → exits "thesis is FLAT"); a long and a short in one sector (pairing when slots bind); every proposal passes `mandate_violations`.
4. **Task 10**: brief Verify `uv run pytest tests/unit/agents/pods -q`; `uv run pytest -q` (serial ~13 min, run in background, never edit src/tests/config meanwhile); `make check`; `make test-integration`; coverage `--cov=src/atlas/agents/pods` (path form); mutation on `src/atlas/agents/pods` (mutmut 3.8.1 overlay, recipe in memory file `atlas-sandbox-commands.md` and Stage 37 `artifacts/mutation/`), survivors classified; self-audit (A-items in worklog; re-check D5 pairing puts a weaker pair ahead of a stronger single, and R8: a 5-day thesis' annualised return is kept when its horizon is clipped to 21, so Stage 41's |μ| ≤ 50% clip matters — note it for Stage 41); `verification.md` (ALL CRITERIA VERIFIED with evidence per criterion: "proposals always satisfy the mandate" = hypothesis property in `test_pod_mandate.py` + `mandate_violations` asserts in pod tests; "invalidated theses always exit" = `test_fls_rules.py::test_a_held_name_whose_thesis_finished_is_a_forced_exit`, `test_fundamental_pod.py::test_an_invalidated_held_thesis_exits_whatever_the_pm_says`, scenarios; "offline tests pass" = brief Verify); `PROGRESS.md` handoff note + Decisions log entries for the test-draft fixes if needed; Backlog lines: Stage 39/40 set their pods' mandates (YAMLs carry permissive defaults); `max_gross` binds target weights only — view pods' gross must be enforced at sizing (Stages 41/43); Stage 41 applies pod trust, not the Director's again; Stage 41 must clip |μ| (short-horizon theses annualise large); `docs/pods.md` (write it in Task 10; check `tests/unit/test_docs*.py` style rules); brief text "min conviction to open (0.55)" left as written, config 0.40 (D11). Commit `stage-38: Pod framework & Fundamental L/S pod`; `git merge-base --is-ancestor main HEAD`; merge into `main` (main checkout not writable from the sandbox: `run_in_terminal` with `git -C ~/Projects/atlas-capital merge --ff-only claude/mystifying-yalow-83a33b`, see memory); merged-result checks; push `main` + branch (`allowed_domains: github.com`); CI on both SHAs.

## Open problems / suspicions
- `ProposalReport.details` default is a plain `dict` (frozen dataclass); fine for now, the pod passes a fresh dict.
- `test_fundamental_pod.py` builds changed configs with `AtlasConfig.model_copy(update=...)` (no validation; only reads `pods[...]` and `quant.features`); acceptable in tests.
- A target weight of exactly 0 counts as "kept" by the mandate (no pod sends weights yet; the stat-arb pod in Stage 40 may: decide then).

## Decisions taken / owed
- Taken (chat 3): the test-draft fixes listed in the worklog (rule-7 AAPL view, registry order = file order, rules test pinned at 0.55, overflow input 1e9); thesis notes shown to the PM without the Director's `[E:]` tags. Nothing owed by the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; commits also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Never `cd` into a package or stage folder in a Bash call (leaves `.claude/.cc-writes`; chat 3 removed two under `Planning/stages/stage-38-pod-framework/`). A `.claude/.cc-writes` at the worktree root is the harness's own (it is under `.claude/`, not in `src/`).
- Red runs with the code present: `git archive HEAD src | tar -x -C $TMPDIR/s38-head` then `PYTHONPATH=$TMPDIR/s38-head/src uv run pytest ...`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md` (Tasks 9–10), `worklog.md` (Chat 3), `src/atlas/agents/pods/*.py`, `tests/unit/agents/pods/pm_helpers.py`, `pod_world.py`.

## Not yet verified (re-run before any claim)
The full suite, `make check`, `make test-integration`, coverage, mutation, Task 9, the package API. Verified in chat 3: the pod tests (157) and core tests, lint, format, mypy.
