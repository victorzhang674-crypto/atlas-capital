# Stage 38 — Pod framework & Fundamental L/S pod · Verification evidence

Filled in with output from commands actually run in this stage's final chat (chat 6, the continuation of [hand-off 5](handoffs/handoff-5.md); Project.md Rule 1). Full raw outputs are under `artifacts/`; the key lines are quoted here.

#### Verification evidence — Stage 38 — 2026-12-13
- Tree checked: commit `35e3d00` plus the 13 part-6 survivor tests (4 test files; `src/`, `config/`, `docs/` unchanged since `fb143d6`, the mutated commit). `git diff -- src tests docs config | shasum -a 256` was `18be8651…d7d8c1a` before and after the run (nothing edited while it ran). The stage commit adds only these tests and the records to that tree.
- Gate (chat 1, on `9b9d28b`): `uv run pytest -q` → 8307 passed, 87 deselected, exit 0 · raw: [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)
- Commands run (this chat, one after another by [artifacts/task10-checks.sh](artifacts/task10-checks.sh)):
  - `uv run pytest tests/unit/agents/pods -q` (brief's Verify) → **226 passed**, exit 0 · raw: [artifacts/verify-pods.txt](artifacts/verify-pods.txt)
  - `uv run pytest -q` → **8533 passed, 92 deselected** (live/llm), exit 0 (31 min 49 s) · raw: [artifacts/pytest.txt](artifacts/pytest.txt)
  - `make check` → exit 0 · raw: [artifacts/make-check.txt](artifacts/make-check.txt)
    - `uv run ruff check .` → All checks passed!
    - `uv run ruff format --check .` → 691 files already formatted
    - `uv run mypy src/atlas` → Success: no issues found in 233 source files
    - pytest (parallel) → 8530 passed; timing tests → 3 passed
  - `make test-integration` → **53 passed, 15 skipped**, exit 0 · raw: [artifacts/make-test-integration.txt](artifacts/make-test-integration.txt)
  - Coverage of `src/atlas/agents/pods` (pod unit tests + `tests/integration/test_fundamental_pod_fixture.py`, branch coverage) → **100%** (771 statements, 236 branches, 0 missed), 231 passed · raw: [artifacts/coverage.txt](artifacts/coverage.txt)
  - Mutation testing of `src/atlas/agents/pods/` (mutmut 3.8.1, parts 5–6) → **1,543 of 1,566 detected (98.5%)**, 23 equivalent, each with its reason · [artifacts/mutation/mutation-summary.md](artifacts/mutation/mutation-summary.md)
- Acceptance criteria (brief):
  - [x] **Proposals always satisfy the mandate** — evidence: `test_pod_mandate.py::test_the_result_always_satisfies_the_mandate` (hypothesis property: any proposal, mandate and book; the clipped result has no `mandate_violations`, and clipping it again changes nothing); every proposal of the pod checked with `mandate_violations(...) == ()` in `test_fundamental_pod.py` (`_check`), `test_fundamental_scenarios.py` (every scenario) and `tests/integration/test_fundamental_pod_fixture.py` (the recorded Stage 36 theses); `Pod.propose_report` always passes the draft through `apply_mandate` and logs each clip (`test_pod_base.py`, the exact `pod.mandate_clip` events). All in the 226 / 8533 / 53 passed above.
  - [x] **Invalidated theses always exit** — evidence: `test_fls_rules.py::test_a_held_name_whose_thesis_finished_is_a_forced_exit` (INVALIDATED, EXPIRED, CLOSED), `test_fundamental_pod.py::test_an_invalidated_held_thesis_exits_whatever_the_pm_says`, `test_fundamental_scenarios.py::test_an_invalidated_held_short_exits_whatever_the_pm_does` (the PM holds it by name, ignores it, fails with `LLMError`, answers low quality) and `::test_every_finished_thesis_closes_its_position`; the Task 9 sabotage run showed these fail when the forced exit is removed ([artifacts/task9-sabotage.txt](artifacts/task9-sabotage.txt)).
  - [x] **Offline tests pass** — evidence: the brief's Verify command (226 passed), the full suite `uv run pytest -q` (8533 passed, 0 failed; the 92 deselected are the `live` / `llm` tests), `make check` exit 0, `make test-integration` 53 passed; no test of the stage calls a network or a real LLM (FakeLLM, in-memory registries, the pod test lake).
- Brief note 1 (calibrate the open threshold): done before relying on it, rule pre-registered (plan D11, owner's answers 2026-12-12), sample run after the top-up: `min_conviction_open` 0.40 in `config/pods/fundamental_ls.yaml` ([worklog](worklog.md) chats 1–2, [artifacts/calibration-sample/](artifacts/calibration-sample/), Decisions log 2026-12-12).
- Brief note 2 (synthetic SHORT and FLAT theses): `test_fundamental_scenarios.py` (23 tests; SHORT above / at / below the threshold, a held INVALIDATED SHORT, FLAT opens nothing and a held name whose thesis turns FLAT exits, the pairing rule) plus the recorded theses in the fixture test.
- Waivers: none

**Result:** ALL CRITERIA VERIFIED
