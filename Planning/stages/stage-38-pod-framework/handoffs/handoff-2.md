# Hand-off 2 — Stage 38 — 2026-12-12

- **Original request (owner's words):** "please plan, execute and audit stage 38"; then, for chat 2: "continue, it has been topped up" (the DeepSeek account).
- **Stage / status:** 38 — Pod framework & Fundamental L/S pod — `IN PROGRESS` (part 2 done).
- **Branch / worktree / last commit:** `claude/mystifying-yalow-83a33b` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/mystifying-yalow-83a33b` · the commit "stage-38 (part 2): calibration sample run, threshold 0.40, test drafts, hand-off 2" (parent `6988835`).
- **Why a hand-off:** the context guard reached 61% while the calibration run went (Rule 7).

## Done so far (with evidence)
- Part 1 (chat 1): gate 8307 passed on `9b9d28b`; plan.md (R1–R9, D1–D11); pre-registration in worklog.md; unverified code drafts in `handoffs/drafts/` (`base.py`, `mandate.py`, `registry.py`, `fundamental_ls.py`).
- Part 2 (chat 2), see [worklog.md](../worklog.md) "Chat 2":
  - Rule 7.6 matched; CI run 49007992328 on `6988835`: success.
  - Balance 14.84 CNY; `check` exit 0; `run` 14/14 theses, 0 failures, USD 0.6913, `exit 0` (`artifacts/calibration-sample-run.txt`); `pool` → **threshold 0.40** (2 of 11 non-FLAT reach 0.55 = 18%; median 0.40). Plan Task 1 ticked except "the value into the YAML" (done in Task 3). Decisions log row added.
  - **Test drafts for Tasks 2–7** (never run): `handoffs/drafts/part2/tests/unit/agents/pods/` (`conftest.py`, `pod_world.py`, `test_pod_contract.py`, `test_pod_config.py`, `test_pod_base.py`, `test_pod_mandate.py`, `test_pod_registry.py`, `test_fls_rules.py`) and `handoffs/drafts/part2/config_snippet.py` (`PodMandate`, `PodPMConfig`). Nothing is in `src/`, `tests/` or `config/` yet.

## Current position
Plan Task 2 is next (nothing of Tasks 2–10 is in the tree).

## Next steps, in order
1. **Rule 7.6** (branch, clean `git status`, `git log -3`, CI on HEAD's full SHA via `api.github.com`). Only `Planning/` changed since the gate; a gate re-run is optional, but the Task 10 suite must run in the chat that claims DONE.
2. **Tasks 2–9 test-first.** For each task: copy its draft test from `handoffs/drafts/part2/tests/...` into `tests/unit/agents/pods/`, run it red, write the code (copy and fix the chat-1 draft in `handoffs/drafts/*.py`), run it green. The test drafts encode these decisions (the chat-1 code drafts do NOT yet; change the code to match):
   - **Task 2** `PodProposal.exits: tuple[Symbol, ...] = ()` (between `target_weights` and `rationale`) and a `model_validator`: messages "views name X more than once", "exits name X more than once", "both a view and an exit: X", "both a target weight and an exit: X". Update the `PodProposal` docstring (exits; views + weights state the whole wanted book). `View` docstring: the 252 is `quant.features.sessions_per_year`.
   - **Task 3** paste `config_snippet.py` into `atlas.core.config` before `PodConfig`; `PodConfig.mandate: PodMandate = Field(default_factory=PodMandate)`, `pm: PodPMConfig | None = None`. **`min_conviction_open` default 0.40** (the calibrated value; the snippet still says 0.55 — fix it, and its docstring: "calibrated 2026-12-12, Stage 38 plan D11"; `test_pod_config.py::test_pm_defaults` must expect 0.40 too). `_default_pods()` gives `fundamental_ls` the mandate (30, 0.60, 21–126) and `PodPMConfig()`. YAML: `config/pods/fundamental_ls.yaml` gets `mandate:` and `pm:` blocks, every key commented (`test_every_yaml_key_has_a_comment`). **The other four pod YAMLs must also get a full `mandate:` block with the permissive defaults and `pm: null`**, because `tests/unit/core/test_config.py::test_every_config_key_is_written_in_yaml` requires every default key in YAML and `test_repo_backtest_profile_fully_populated` requires YAML == defaults. Run `tests/unit/core/test_config.py` too.
   - **Task 4** `base.py`: `PodBook.weights` a `FrozenDict` (`atlas.core.types.base`); `from_positions` checks `nav.is_finite()` before `> 0`; `Pod.propose_report` raises `AtlasError` ("…needs an active run context") before `draft` when it has an `AuditLog` and `current_run_context()` is None; `PodContext.__post_init__` refuses trust values that are not finite and > 0; `outlook` typed `MacroOutlook | OutlookLike | None` with an `OutlookLike` Protocol (`output`, `low_quality`) in `base.py` (do not import `atlas.orchestration`); `outlook_of` raises `TypeError` for anything else (also for ints). `is_due` weekly as drafted.
   - **Task 5** `mandate.py`: rule 7 = every held name that ends with no view and no weight goes into `exits`, with detail "held name dropped by rule <rule>" / "held name outside the pod universe" / "held name neither kept nor exited"; `mandate_violations` reports "held X is neither kept nor exited" (replaces the draft's "outside the universe is not exited"); exits keep input order, added ones follow in ticker order. Hypothesis property + idempotence as in the test.
   - **Task 6** `registry.py` as drafted (`default_factories`). `fundamental_ls_factory` passes `audit=agent_kwargs.get("audit")` to the pod and `sessions_per_year=atlas.quant.features.sessions_per_year`.
   - **Task 7** `fundamental_ls.py` rules: `annualised(p50, horizon_days, *, sessions_per_year)` raising `ValueError` "…cannot be annualised" on a non-finite result (and on horizon ≤ 0); `view_from_thesis(thesis, trust, *, sessions_per_year)`; `build_slate(..., sessions_per_year)`; held checks in this order: outside the universe → "outside the pod universe"; side not allowed → "held short, which the mandate does not allow" (or long); no thesis → "no thesis"; not ACTIVE → "thesis <STATUS>"; FLAT → "thesis is FLAT"; cannot be annualised → forced exit with that text; same direction → hold; flip → candidate or "thesis flipped to X; cannot open: <problem>". Candidate problems: "outside the pod universe", "<DIR> not allowed by the mandate", "conviction {c} below the open threshold {t}" (plain `{}` formatting, not `.2f`), "thesis N sessions old, over M", annualisation. `decide(..., sessions_per_year)` as drafted. Remove `_ = math` and `TRADING_DAYS_PER_YEAR`.
   - **Task 8** (test still to write, see plan.md Task 8): prompt `src/atlas/agents/prompts/pod_fundamental_ls.j2` `{# version: 1 #}` with the `_date_rules`, `_output_rules`, `_data_block`, `_memory` partials (see `director.j2`); `check_output` also requires each decision to cite its own name's `thesis:<id>:v<n>` id; failed PM (`LLMError`) → status `failed`, logged, in the audit details; a `ValueError` propagates; no LLM call when the slate has no candidate and no hold; details carry `pm_status`, `pm_error`, `trust`, `forced_exits`, `candidates`, `ineligible`.
   - **Task 9**: with 0.40, of the recorded fixtures AAPL LONG 0.55 and **XOM LONG 0.45 open**, JPM FLAT does not (read the configured value in the test). Plus the synthetic SHORT / INVALIDATED / FLAT / pair cases (brief note 2). The pod world lake (`pod_world.build_pod_world`) gives real `DataView` universe and sectors.
   - Package `src/atlas/agents/pods/__init__.py` + `test_pods_package.py::test_public_api`.
3. **Task 10**: brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage, mutation (mutmut recipe in the memory file / Stage 37 `artifacts/mutation/`); self-audit (re-check the pairing rule D5 and R8's horizon clip); `verification.md`; `PROGRESS.md` handoff note; Backlog lines: Stage 39/40 set their pods' mandates (YAMLs carry permissive defaults); **`max_gross` only binds target weights — view pods' gross must be enforced at sizing (Stages 41/43 must apply each pod's `max_gross`)**; Stage 41 applies pod trust, not the Director's again; `docs/pods.md`; the brief's "min conviction to open (0.55)" now reads 0.40 in config (brief text left as written: changing it needs the owner). Commit `stage-38: Pod framework & Fundamental L/S pod`; `git merge-base --is-ancestor main HEAD`; merge into `main`; merged-result checks; push; CI.

## Open problems / suspicions
- All code drafts and test drafts are unverified; expect small fixes (e.g. `pod_world.build_pod_world` may need more lake tables for `DataView.universe`'s quality report — see `tests/unit/data/view_helpers.py::build_world`).
- The pairing rule D5 puts a weaker pair ahead of a stronger single when slots bind; audit it.

## Decisions taken / owed
- Taken: threshold 0.40 by the owner's pre-registered rule (Decisions log 2026-12-12). Nothing owed by the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s38 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; commits also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`. Serial suite ~13 min.
- Never `cd` into `src/atlas/...` in a Bash call (leaves `.claude/.cc-writes`; it happened once in chat 2 and was removed).
- No long job is running. The keep-awake hold ends when this session idles.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `brief.md`, `plan.md`, `worklog.md`, `handoffs/drafts/*.py`, `handoffs/drafts/part2/**`.

## Not yet verified (re-run before any claim)
Everything in Tasks 2–10. Verified in chat 2: the calibration run and `pool` (artifacts committed).
