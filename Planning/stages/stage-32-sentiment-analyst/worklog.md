# Stage 32 — Sentiment analyst agent · Work log

Dated, in order. Branch `claude/stage-32-planning-audit-02f852` (worktree `.claude/worktrees/stage-32-planning-audit-02f852`), from `97e3c69` (= `main` = `origin/main`).

## 2026-11-29

### Start
- Kick-off (owner): "Please plan, execute and audit stage 32."
- Read Project.md, PROGRESS.md (Stage 31 DONE, ALL CRITERIA VERIFIED), the brief, Stage 31's plan, tools, analyst, tests and fixture recorder, the agent framework (`BaseAgent`, `evidence.py`, `checks.py`), Stage 12's `atlas.data.sentiment` (lexicon, aggregate, social) and `DataView`.
- Fresh worktree: `uv sync --group dev` (cache `$TMPDIR/uv-cache-s31`), exit 0 in 4.5 s.
- Gate: Stage 31 DONE; `uv run pytest -q` (the worktree venv's pytest on a clean `git archive` extract of `97e3c69`, `PYTHONPATH=<extract>/src`, run from the extract) → 5951 passed, 84 deselected, exit 0 in 9 min 7 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)).
- Copied the template; wrote [plan.md](plan.md) (decisions D1–D9, tasks 1–10). PROGRESS.md: Stage 32 `IN PROGRESS`.

### Task 1 — output contract (D1)
- Did: tests first (`tests/unit/core/types/test_types_sentiment.py`, 31 cases incl. parametrised); red: `ImportError: cannot import name 'ScoreDivergence'`. Then `SentimentScore` (float in [-1, 1], bools refused), `ScoreDivergence` (`explanation`, `evidence_ids` with at least one id: a claim) and `SentimentReport(AnalystReport)` (`sentiment_score`, `baseline_score`, `divergence`, all optional) in `atlas.core.types.research`, exported from `atlas.core.types`; samples added to `test_types_roundtrip.py` (its one-sample-per-model rule failed first, as expected).
- Ran: `uv run pytest tests/unit/core/types -q` → 354 passed.

### Task 2 — per-article scores (D6)
- Did: tests first (`tests/unit/data/sentiment/test_sentiment_detail.py`, 9); red: collection error (no `DETAIL_SCORE_COLUMNS`). Then `decay_weights` (the weights `decayed_sentiment` now uses), `Sentiment._chosen` (the rows the aggregate uses, with their score), `Sentiment.detail` (`DETAIL_SCORE_COLUMNS`: Stage 11's detail columns + `score` + `weight`, the most weight first, then newest, then id), exported from `atlas.data.sentiment`. `DataView.sentiment_detail(symbol)` (guarded with `guard_frame`, cached, a copy per call): the DataView PIT suite's method tables gained it (`METHODS`, `LEAKS`, `SINGLE`) and `test_sentiment_matches_reader` checks it; red first (8 failed: public API, leak, guard, blocked, read-only), then green.
- Ran: `tests/unit/data/sentiment/test_sentiment_detail.py` → 9 passed; `tests/unit/data/test_view_pit.py` → 154 passed; `uv run pytest tests/unit/data -q -n 4` → 1379 passed (Stage 12's aggregate tests unchanged).
- Deviation from the brief's file list: `atlas/data/sentiment/aggregate.py`, `__init__.py` (Stage 12) and `atlas/data/view.py` (Stage 13) change.

### Task 3 — `agents.sentiment` config (D8)
- Did: tests first (`tests/unit/agents/research/test_sentiment_config.py`); red: collection error. Then `SentimentAnalystConfig` (11 keys, bounds, `trend_short < trend_long < series_days`, `series_step` and `min_history` ≤ `series_days`) on `AgentsConfig.sentiment`, and the commented `agents.sentiment` block in `config/fund.yaml`.
- Ran: the config test + `test_news_config.py` + `tests/unit/test_repo_docs.py` + `tests/unit/core` (`-n 4`) → 1124 passed; `ruff check .` clean, `ruff format --check .` 549 files formatted, `mypy src/atlas` no issues in 194 files.

### Hand-off (context guard at 60%)
- The context guard reported 322,854 tokens (60% of the compaction point) after Task 3. Committed here as `stage-32 (part 1)` and handed off (Rule 7): [handoffs/handoff-1.md](handoffs/handoff-1.md). Untested drafts of Task 4–7 files written before the gate finished are kept in `handoffs/drafts/` (`*.draft`, not code yet: they must go through red → green in the next chat).
