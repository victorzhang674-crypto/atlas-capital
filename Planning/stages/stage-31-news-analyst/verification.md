# Stage 31 — News & event analyst agent · Verification evidence

Output of commands run in this stage's chat (Project.md Rule 1); raw files in [artifacts/](artifacts/). The final run is on the finished tree (the uncommitted working tree on `068775f`, committed unchanged as the stage commit); two earlier full runs are in the [worklog](worklog.md) (the first failed: `uv` could not use its sandbox-blocked cache, a script slip; the second failed collection on a test-module name clash with Stage 11, fixed by a rename).

#### Verification evidence — Stage 31 — 2026-11-28
- Commands run (this chat):
  - Gate (before any work, on a clean extract of `068775f`): `uv run pytest -q` → 5754 passed, 83 deselected, exit 0 · raw: [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)
  - `uv run pytest tests/unit/agents/research/test_news.py -q` (brief's Verify) → 60 passed, exit 0 · raw: [artifacts/verify-brief.txt](artifacts/verify-brief.txt)
  - `uv run pytest -q` → 5928 passed, 84 deselected (live/llm/integration), exit 0 · raw: [artifacts/pytest-full.txt](artifacts/pytest-full.txt)
  - `make check` → exit 0 · raw: [artifacts/make-check.txt](artifacts/make-check.txt)
    - `uv run ruff check .` → All checks passed!
    - `uv run ruff format --check .` → 544 files already formatted
    - `uv run mypy src/atlas` → Success: no issues found in 194 source files
    - pytest (parallel) 5925 passed + timing 3 passed
  - `make test-integration` (what CI runs besides `make check`) → 48 passed, 15 skipped, exit 0 · raw: [artifacts/test-integration.txt](artifacts/test-integration.txt)
  - `uv run pytest tests/unit/agents/research/test_news_analyst_live.py -m llm -s -q` (live DeepSeek, `DEEPSEEK_API_KEY` from the main checkout's `.env`) → 1 passed, status ok, 2 calls (one repair turn), 24 ids cited, USD 0.003059 · raw: [artifacts/live-test.txt](artifacts/live-test.txt)
  - Recording (`artifacts/record_fixture.py`): main lake vs fixture slice, AAPL's 47 items → 47 of 47 equal · raw: [artifacts/fixture-compare.txt](artifacts/fixture-compare.txt); live run → status ok, 1 call, 6,684 + 1,763 tokens, USD 0.0021 · [artifacts/live-run.txt](artifacts/live-run.txt)
  - Main lake read-only check (AAPL on 5 days incl. 2020-03-16 and 2015-01-05, KVUE young listing, SMCI, SIVB former member, GEHC before listing, MSFT holiday week) → 10 cases, 16–47 items in 0.6–2.7 s, no item timed at or after its cutoff, exit 0 · raw: [artifacts/main-lake-check.txt](artifacts/main-lake-check.txt)
  - Coverage → `agents/tools/news_tools.py` 100%, `agents/research/news.py` 100% (553 tests of `agents/research`, the two framework tests and the types test) · raw: [artifacts/coverage.txt](artifacts/coverage.txt)
  - Mutation testing (mutmut 3.8.1 on `news_tools.py` and `research/news.py`) → 707 of 717 killed (98.6%); the 10 left are equivalent · [artifacts/mutation/mutation-summary.md](artifacts/mutation/mutation-summary.md)
- Acceptance criteria (brief: "Every catalyst has an evidence ID; the empty-news path is tested; offline replay works. Recorded as Stage 29's fixtures are (exported cache + lake slice under `tests/fixtures/recorded/`)"):
  - [x] Every catalyst has an evidence ID — evidence: `NewsCatalyst.evidence_id` is required and non-empty (`test_types_news.py`); it is a framework citation (`test_agents_single_evidence_id.py`: an unknown id is unknown, an empty one uncited); `test_every_catalyst_has_an_evidence_id_the_run_showed`, `test_an_unknown_catalyst_id_gets_the_citation_repair`, `test_a_schema_violation_is_repaired_by_the_gateway` (a catalyst without it), and the replay test (every recorded catalyst's id was shown and cited)
  - [x] The empty-news path is tested — evidence: `test_with_no_news_*` (a good report passes and keeps its event catalyst; the three guard problems are exact; only `news_flow` must be FLAT), `test_the_cap_holds_even_when_the_repair_fails` (confidence 0.2, below the 0.3 low-quality cap), `test_a_missing_news_table_is_the_empty_path_with_a_citable_gap`, `test_no_article_is_a_citable_zero`, `test_says_no_news*`
  - [x] Offline replay works — evidence: `test_the_recorded_aapl_run_replays_offline` (no key, `OfflineProvider`, `replay_only`, no lake but the slice: the recorded report equals `expected_report.json`, one call = one cache hit, cost 0, citations ok, no uncited number)
  - [x] Recorded as Stage 29's fixtures are — evidence: `tests/fixtures/recorded/stage-31-news-aapl-2024-05-01/` (`lake/` from `slice_lake`, `llm_cache.jsonl` from `atlas llm cache export`, `expected_report.json`, `run.json`, `README.md`); slice equal to the main lake on 47 of 47 items
  - [x] In-scope items (the four tools, the prompt, the output with catalysts, the guard) — evidence: [artifacts/audit-report.md](artifacts/audit-report.md), brief line by line
- Waivers: none

**Result:** ALL CRITERIA VERIFIED

- Stage commit `38c8203`; `origin/main` (`207243a`) merged into the branch as **`e6dfcea`** (no conflict). Merged result: `uv run pytest -q` → 5930 passed, 84 deselected, exit 0 · `make check` → exit 0 (ruff clean, 544 files formatted, mypy clean on 194 files, 5927 + 3 timing passed) · `make test-integration` → 48 passed, 15 skipped, exit 0 · raw: [artifacts/merged-pytest.txt](artifacts/merged-pytest.txt), [artifacts/merged-make-check.txt](artifacts/merged-make-check.txt), [artifacts/merged-integration.txt](artifacts/merged-integration.txt)
- Pushed `main` and the stage branch at `6eaecd9` (level with `origin`; `main` fast-forwarded in the owner's Terminal panel: the sandbox cannot write the main checkout); `git branch --merged main` lists the stage branch; CI (`make check` + `make test-integration`) success on both runs (46180673592 main, 46180601300 branch) · raw: [artifacts/ci-runs-6eaecd9.json](artifacts/ci-runs-6eaecd9.json)

## Re-audit — 2026-11-28
Owner-requested re-audit of the whole stage: [artifacts/reaudit/reaudit-report.md](artifacts/reaudit/reaudit-report.md). Two small defects fixed test-first (R1 empty-news statement scoped to "Material vs noise:", R2 New York dates in tool texts). Re-run on the fixed tree (raw output in `artifacts/reaudit/`): brief Verify 61 passed, exit 0 · `uv run pytest -q` 5934 passed, 84 deselected, exit 0 · `make check` exit 0 (ruff clean, 544 files formatted, mypy clean on 194 files, 5931 + 3 timing passed) · `make test-integration` 48 passed, 15 skipped, exit 0 · coverage 100% of `news_tools.py` and `research/news.py`. Every acceptance criterion still holds: **ALL CRITERIA VERIFIED**.


#### Phase 4 checkpoint Tier 2 item 3 (catalyst dates are sourced, Codex A7) — 2026-12-09
- Commands run (this chat), after the change (script [artifacts/phase4-checkpoint-tier2-item3-checks.sh](artifacts/phase4-checkpoint-tier2-item3-checks.sh); keys unset, offline):
  - Gate before the change, `uv run pytest -q` on `cc95e0b` → 8193 passed, 87 deselected, exit 0 · raw: [artifacts/phase4-checkpoint-tier2-item3-gate.txt](artifacts/phase4-checkpoint-tier2-item3-gate.txt)
  - `uv run pytest -q` → 8214 passed, 87 deselected, exit 0 · raw: [artifacts/phase4-checkpoint-tier2-item3-pytest.txt](artifacts/phase4-checkpoint-tier2-item3-pytest.txt)
  - `make check` → exit 0: All checks passed · 667 files already formatted · mypy no issues in 227 source files · 8211 passed in parallel + 3 timing passed · raw: [artifacts/phase4-checkpoint-tier2-item3-make-check.txt](artifacts/phase4-checkpoint-tier2-item3-make-check.txt)
  - Brief's Verify `uv run pytest tests/unit/agents/research/test_news.py -q` → 68 passed, exit 0 · raw: [artifacts/phase4-checkpoint-tier2-item3-verify-news.txt](artifacts/phase4-checkpoint-tier2-item3-verify-news.txt)
  - Shared checks `test_research_checks.py` → 43 passed; the other analysts' Verify files (they share `checks.py`): fundamental 31, technical 33, sentiment 82, macro 111, quant 84 passed; debate 162 passed · raw: `artifacts/phase4-checkpoint-tier2-item3-verify-*.txt`
  - Stage 36 Verify `uv run pytest tests/unit/agents -q && uv run atlas research AAPL --date 2024-05-01 --replay` → 2165 passed, 9 deselected; AAPL LONG 0.45 offline · raw: [artifacts/phase4-checkpoint-tier2-item3-verify-36.txt](artifacts/phase4-checkpoint-tier2-item3-verify-36.txt)
  - `atlas research JPM|XOM --date 2024-05-01 --replay` (no lake) → exit 0, JPM LONG 0.40, XOM FLAT 0.15 (unchanged) · raw: `artifacts/phase4-checkpoint-tier2-item3-replay-cli-*.txt`
  - `make test-integration` → 48 passed, 15 skipped (no lake in this worktree), exit 0 · raw: [artifacts/phase4-checkpoint-tier2-item3-integration.txt](artifacts/phase4-checkpoint-tier2-item3-integration.txt)
  - Red first on the unchanged code: [artifacts/phase4-checkpoint-tier2-item3-red.txt](artifacts/phase4-checkpoint-tier2-item3-red.txt) (import error; 16 `stated_days` failures; then the "Sept. 2024" case on the first draft's regex)
  - The rule over every recorded news answer: [artifacts/phase4-checkpoint-tier2-item3-recorded-catalysts.txt](artifacts/phase4-checkpoint-tier2-item3-recorded-catalysts.txt) (script [artifacts/phase4-checkpoint-tier2-item3-scan.py](artifacts/phase4-checkpoint-tier2-item3-scan.py)): no answer fails; no re-record, no live call
  - Secrets scan of the changed and new files → 0 hits · raw: [artifacts/phase4-checkpoint-tier2-item3-secrets-scan.txt](artifacts/phase4-checkpoint-tier2-item3-secrets-scan.txt)
- Acceptance criteria unchanged and still evidenced (the replay test now also runs the date rule on a real sourced date: `test_the_recorded_aapl_run_replays_offline`, `test_the_recorded_run_has_a_dated_article_catalyst_the_rule_accepts`).
- Waivers: none

**Result:** ALL CRITERIA VERIFIED
