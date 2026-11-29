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

## 2026-11-29 (part 2, new chat from [handoff-1.md](handoffs/handoff-1.md))

### Rule 7.6 checks
- `git status` clean, `git log -1` = `65a5620`, branch `claude/stage-32-planning-audit-02f852`: as recorded.
- Re-ran the hand-off's green tests (`tests/unit/core/types tests/unit/data/sentiment tests/unit/data/test_view_pit.py tests/unit/agents/research/test_sentiment_config.py`, `-n 4`) → 601 passed. No mismatch.

### Task 4 — test world
- Did: `test_sentiment_world.py` first (red: `ModuleNotFoundError: sentiment_world`), then `tests/unit/agents/research/sentiment_world.py` from the draft (stray `__all__` and the unused `timedelta` import removed) and the `sworld` fixture in `conftest.py`.
- Found while making it green: identical daily headlines are copies under Stage 11's fuzzy de-duplication (48 h window, ratio 92), which would have left one article in three. Headlines now rotate through five topics with no lexicon word (`TOPICS`), so each session's article is an original; `headline_score(i)` gives its lexicon score (+1 / 0 / -1).
- The dirty lake's later bar was a halving at first; the quality checks read it as an unrecorded 2:1 split (critical) and block every symbol on a later view, which made the "later view sees the later rows" test impossible. Now a 15% drop (an outlier warning only).
- Ran: `test_sentiment_world.py` → 8 passed (incl. a check that the dirty lake really holds the later rows, so the PIT tests are not vacuous).

### Tasks 5–6 — the tools
- Did: `test_sentiment_tools.py` (35 cases) and `test_sentiment_tools_pit.py` (8) first; red: collection error (`atlas.agents.tools.sentiment_tools` missing). Then `src/atlas/agents/tools/sentiment_tools.py` from the draft: the placeholder `_unused` and its `datetime` import removed; the series text reads "one session in every 5" (no "5th"); `_compound` takes the frame and a symbol and gives NaN when the symbol has no column (a blocked benchmark), instead of a `KeyError`.
- Expected values in the tests are computed from the definitions (mid-rank percentile, sample standard deviation, the world's closes, Stage 12's daily series), not from the tool's output.
- The tools package docstring already says "one `<name>_tools.py` per analyst" from Stage 29 on: no change needed.
- Ran: the three test files (`-n 4`) → 46 passed; `ruff check`, `ruff format`, `mypy` on the module clean.

### Task 6 addition — `reading` (for the contrarian rule)
- The analyst needs the level item's numbers (percentile, extreme side) without parsing text. Tests first (`test_reading_holds_the_level_items_numbers`, `test_extremes_are_at_or_beyond_the_threshold`, 8 cases; red: `AttributeError`). Then `SentimentReading`, `extreme_side`, `reading` in `sentiment_tools`; `_level` now writes its text from the same reading, so the text and the checks cannot disagree.
- Defect found by the parametrised test (in the draft): `p <= 1 - high` misses p = 0.1 with `high` 0.9, because `1 - 0.9` is 0.0999… in floating point, so a reading exactly at percentile 10 was "not extreme". Now `1 - p >= high`.
- Ran: tools + PIT tests → 46 passed.

### Task 7 — the validator, the prompt and `SentimentAnalyst`
- Did: `test_sentiment.py` first (55 cases); red: collection error (`atlas.agents.research.sentiment` missing). Then `src/atlas/agents/research/sentiment.py` (`SentimentAnalyst`, `sentiment_registry`, `anchoring_problems`, `contrarian_problems`, `SIGNALS`, `SECTIONS`, `MEMORY_QUERY`, `SCORE_SLACK`), the prompt `src/atlas/agents/prompts/sentiment_analyst.j2` (from the draft), exports in `atlas/agents/research/__init__.py`, golden `tests/unit/agents/research/golden/sentiment_analyst_prompt.txt` (written with `ATLAS_UPDATE_GOLDEN=1`, read in full).
- Fixed while going green: my `_settings` helper shadowed `BaseAgent._settings` (the agents config) → renamed `_options`. The "peer's article" test first used the built-in `news` tool, which this agent does not offer (only its three tools are offered); it now calls `get_sentiment_series` for BBB on 2024-04-08, when BBB has articles.
- Refinements of plan D2/D3 (recorded in the Decisions log row):
  - **Contrarian rule** (`contrarian_problems`, D3 made checkable): FLAT unless the baseline is extreme against the stock's own history; never LONG at an extreme high nor SHORT at an extreme low; FLAT when there is no percentile. Uses `reading`, so it is deterministic.
  - **A divergence that cites no justifier is dropped by `finalize`** (and is a `check_output` problem even inside the band): a consumer can then read `divergence` as "a justified departure"; the model's text stays in the trace.
  - **The clamp has no [-1, 1] bound**: an unjustified score beyond the band is itself in [-1, 1], so the nearest edge of the band lies between the baseline and that score (comment in the code); a bound would be dead code.
- Defect found by reviewing the golden prompt: the level item shows the baseline rounded (-0.70 for -0.6954), and the repair message printed the band rounded to the nearest too ("[-1.00, -0.40]"), yet -1.00 is 0.3046 away: a model following the message would fail again. Tests first (`test_the_band_in_the_messages_is_rounded_inwards`, `test_the_prompt_warns_that_the_baseline_is_shown_rounded`; red), then `_band` rounds its ends inwards (lower up, upper down, after `round(…, 6)` so exact ends stay) and the prompt says the level item shows the baseline rounded, so stay a little inside the band. Golden regenerated and re-read.
- Ran: `uv run pytest tests/unit/agents/research/test_sentiment.py -q` → 57 passed; `ruff check .` clean, `ruff format --check .` 556 files formatted, `mypy src/atlas` no issues in 196 files; `tests/unit/agents tests/unit/test_repo_docs.py -n 4` → 1009 passed.

### Task 8 — recorded live fixture (D9)
- Main-lake check first (read only): AAPL has 2,112 article versions from 2023-11-01 to the as-of, every one with a stored `news_sentiment` score (the hand-off's open question): so the slice with the committed excerpt can reproduce the main lake's evidence.
- `artifacts/record_fixture.py` (from Stage 31's): parts with their own symbols (news of AAPL only: SPY-tagged market news is not read by this analyst), prices of AAPL and SPY since 2023-01-01; `news_sentiment` has no symbol column, so `slice_lake` would copy every stock's scores: the script writes the stored scores of exactly the sliced articles (known before the cutoff). The main side of `compare` points `data.sentiment.lexicon_file` at the main checkout's licensed dictionary (read only; first run failed on the relative default path, `record-compare.txt` is the second run).
- `fixture` → 2,103 articles, 2,103 scored versions, 666 bars, 0.76 MB ([record-fixture-step.txt](artifacts/record-fixture-step.txt)). `compare` → **17 of 17 items equal** (main lake with the full dictionary vs slice with the excerpt; baseline +0.1039 from 104 articles on both; nothing blocked) ([record-compare.txt](artifacts/record-compare.txt)).
- `live` (DeepSeek `deepseek-flash`, quick tier, cache `read_write`, excerpt lexicon as in the replay): status `ok`, 2 LLM calls — the grounding check caught "+0.10" written in "Score vs baseline:" without the level item's tag, and the repair fixed it; 8,481 + 2,168 tokens, USD 0.0026; score +0.02 vs baseline +0.104 (in the band), contrarian SHORT at percentile 98 (an extreme high) ([record-live.txt](artifacts/record-live.txt)). `export` → `llm_cache.jsonl` (2 entries). Secret scan of the fixture and artifacts for the key: none.
- Tests: `recorded_sentiment.py` (fixture constants, `replay_lexicon`), `test_the_recorded_aapl_run_replays_offline` in `test_sentiment.py` (no keys, `OfflineProvider`, `replay_only`: the recorded report, citations ok, every number tagged, anchored on the exact baseline, cost 0) → 1 passed; `test_sentiment_analyst_live.py` (`llm`) run once with the key: status `ok`, 2 calls, USD 0.0016, score +0.05, anchored ([live-test.txt](artifacts/live-test.txt)).
- Fixture README written.

### Part 2 safe boundary (context guard at 60% after Task 8)
- Ran: `ruff check .` clean; `ruff format --check .` 559 files formatted; `mypy src/atlas` no issues in 196 files; `tests/unit/agents tests/unit/data/sentiment tests/unit/data/test_view_pit.py tests/unit/core/types tests/unit/test_repo_docs.py -n 4` → 1584 passed ([part2-tests.txt](artifacts/part2-tests.txt)).
- Committed as `stage-32 (part 2)`; hand-off [handoffs/handoff-2.md](handoffs/handoff-2.md).
