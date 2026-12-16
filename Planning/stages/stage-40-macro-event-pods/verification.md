# Stage 40 — Global Macro & Event-Driven pods · Verification evidence

Filled in with output from commands actually run in this stage's final chat (part 12, the continuation of [hand-off 11](handoffs/handoff-11.md) and, after the owner's usage limit, of [hand-off 12](handoffs/handoff-12.md); Project.md Rule 1). Full raw outputs are under `artifacts/`; the key lines are quoted here.

#### Verification evidence — Stage 40 — 2026-12-16
- Tree checked: commit `fda5303` ("stage-40 (part 11): mutation finished, summary, hand-off 11"; CI run 49802961638 success). `git rev-parse HEAD:<dir>` for `src`, `tests`, `config`, `docs` was `35c6641…`, `a7c44a8…`, `daf53fb…`, `40781c4…` before and after the run, and `git status` showed only the new artifacts. Every later commit of the stage adds records only (`git diff fda5303 <stage commit> --stat -- src tests config docs` is empty).
- Gate (chat 1, on `592ed13`): `uv run pytest -q` → 8716 passed, 92 deselected, exit 0 · raw: [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)
- Commands run (this chat, one after another by [artifacts/task10-checks.sh](artifacts/task10-checks.sh)):
  - `uv run pytest tests/unit/agents/pods -q` (brief's Verify) → **792 passed**, exit 0 · raw: [artifacts/verify-pods.txt](artifacts/verify-pods.txt)
  - `uv run pytest -q` → **9139 passed, 92 deselected** (live/llm), exit 0 (12 min 6 s; `nanobind: leaked …` lines after the summary are DuckDB's binding warning at interpreter exit, not a test result) · raw: [artifacts/pytest.txt](artifacts/pytest.txt)
  - `make check` → exit 0 · raw: [artifacts/make-check.txt](artifacts/make-check.txt)
    - `uv run ruff check .` → All checks passed!
    - `uv run ruff format --check .` → 718 files already formatted
    - `uv run mypy src/atlas` → Success: no issues found in 238 source files
    - pytest (parallel) → 9136 passed; timing tests → 3 passed
  - `make test-integration` → **53 passed, 15 skipped**, exit 0 · raw: [artifacts/make-test-integration.txt](artifacts/make-test-integration.txt)
  - Coverage (pods + both light-research test files, branch coverage) → **100%** on every new or changed module: `event_driven.py` 700 statements / 228 branches, `global_macro.py` 375 / 114, `light_research.py` 172 / 20, `mandate.py` 141 / 70, `registry.py` 56 / 10; 832 passed · raw: [artifacts/coverage.txt](artifacts/coverage.txt)
  - Pods folder three times (`-n 4`, flakiness) → 792 passed, exit 0, each time · raw: [artifacts/pods-3x.txt](artifacts/pods-3x.txt)
  - Mutation testing of `global_macro.py`, `event_driven.py`, `light_research.py` (mutmut 3.8.1, parts 7–11) → **3,155 of 3,229 detected (97.7%)**, 74 equivalent, each with its reason; the final plain round on the final source: 17 killable exit 1, 74 equivalent exit 0, all as expected · [artifacts/mutation/mutation-summary.md](artifacts/mutation/mutation-summary.md)
  - Real-lake smoke run on the final source (in-sample, DeepSeek) → **ALL CHECKS OK**, `probe` and `live` exit 0 (DeepSeek; agent costs USD 0.217; the probe equals the first run's apart from timings) · [artifacts/smoke-final/summary.json](artifacts/smoke-final/summary.json) · [artifacts/smoke-final/report.txt](artifacts/smoke-final/report.txt)
- Acceptance criteria (brief):
  - [x] **Both pods produce valid proposals offline** — evidence: `test_global_macro_pod.py::test_a_valid_proposal_offline` and `test_event_pod.py::test_a_valid_proposal_offline` (scripted FakeLLM, offline lake fixture: a `PodProposal` inside the mandate, `mandate_violations` empty); every pod test runs offline (no network or LLM in unit tests). All in the 792 / 9139 passed above. Smoke run on the real lake: Global Macro on 2020-03-23 and 2021-06-07 (27 and 18 views, PM ok, `mandate_violations` empty, no clip, every horizon 63 in 21–126) and Event-Driven on 2021-04-26 (8 pre-event names researched by the light path, none failed; 7 drift trades opened, target weights only, every |w| ≤ 1.2% ≤ 1.5%, gross 0.0735, no clip).
  - [x] **Event exits trigger at horizon** — evidence: `test_event_pod.py::test_event_exits_trigger_at_horizon` (each trade live before its `exit_by`, closed at its `exit_by` decision, session by session), `::test_a_skipped_day_still_exits_overdue_trades`; `test_event_rules.py::test_a_drift_short_with_uncertain_borrow_exits_before_the_next_earnings`; `test_event_pod_edges.py::test_a_drift_short_exits_before_an_estimated_date_beyond_its_horizon[23]` and `[24]` (A10). Smoke run: the 7 drift trades opened on 2021-04-26 stayed live until their `exit_by` 2021-05-25 and closed at that decision (21 sessions after entry); none closed early, none live past its `exit_by`, nothing unclosed.
  - [x] **The macro trend-conflict rule is enforced** — evidence: `test_global_macro_rules.py::test_against_strong_trend`, `::test_a_view_against_a_strong_trend_needs_the_conviction`, `::test_a_held_etf_whose_view_breaks_the_rule_exits`; `test_global_macro_pod.py::test_the_trend_conflict_rule_end_to_end`, `::test_a_held_etf_whose_view_breaks_the_rule_exits`. Smoke run: every view of both days checked: none against a strong trend (|b| ≥ 0.5; 29 of 30 and 28 of 30 ETFs strong) below conviction 0.7, nothing dropped by the rule; on 2021-06-07 the PM itself declined an XLY short at conviction 0.40, citing the 0.70 threshold.
- Self-audit (brief and spec §3, §6–§8 against the code): A1–A10 in [worklog.md](worklog.md) (chats 6–11); A5, A6, A7, A8, A9 and A10 fixed test-first.
- Waivers: none
- Git: stage commit `stage-40: Global Macro & Event-Driven pods` (records only on top of `fda5303`); the merge into `main`, the merged-result checks, the pushes and CI are recorded by the records commit on top ([worklog.md](worklog.md) chat 12).

**Result:** ALL CRITERIA VERIFIED
