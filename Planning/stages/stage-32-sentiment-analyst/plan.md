# Stage 32 — Sentiment analyst agent · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Kick-off (owner's words):** "Please plan, execute and audit stage 32." Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 31 is DONE ([verification.md](../stage-31-news-analyst/verification.md) says ALL CRITERIA VERIFIED); `uv run pytest -q` on a clean `git archive` extract of `97e3c69` → see [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt) (2026-11-29)

## Collisions with the overall plan
None. Roadmap row 32 (S, depends on 12, 28); spec §6 "Sentiment Analyst | LLM + tools | quick | `AnalystReport`"; spec §7 `AnalystReport{…}`.

The brief asks for "the LLM's sentiment score" and a validator that keeps it within ±0.3 of the numeric baseline. `AnalystReport` has no score field, so, as in Stages 30 and 31, the output is `SentimentReport`, a subclass of `AnalystReport` with the extra fields (D1). Every consumer of an `AnalystReport` takes it. Not a collision: nothing the spec states changes.

## Decisions (recorded in PROGRESS.md › Decisions log)

- **D1 Output contract.** `atlas.core.types.research` gains `ScoreDivergence` (`explanation`, `evidence_ids` with at least one id: a claim, so the framework's citation check covers it) and `SentimentReport(AnalystReport)` with `sentiment_score: float | None` in [-1, 1] (the analyst's read, on the lexicon's scale: -1 all negative, +1 all positive; `None` only when there is no baseline), `baseline_score: float | None` in [-1, 1] (the numeric baseline; **set by the analyst's `finalize`**, the model's value is replaced, so a consumer always sees the true anchor) and `divergence: ScoreDivergence | None` (why the score leaves the band). Rejected: a field on `AnalystReport` (changes every analyst's schema and Stages 29–31's recordings).
- **D2 The anchor and its validator (the brief's acceptance criterion).** The baseline is Stage 12's decayed lexicon score at the as-of cutoff (`DataView.sentiment`: relevance- and age-weighted mean of the articles of the last `data.sentiment.lookback_days` = 14 calendar days, half-life 3 days; NaN without articles). `anchoring_problems(report, baseline, band, justifiers)` is the validator: with a baseline, the score is required and `|score - baseline| <= anchor_band` (0.3, `agents.sentiment`; float slack 1e-9) unless `divergence` cites at least one *justifier*: an article (`news:`) or social post (`social:`) of the stock shown by the prefetch (a computed item, a peer's item or the short-interest stub cannot justify a departure from the stock's own baseline). Without a baseline the score must be `null` unless justified the same way. It runs twice: in `check_output` (problems get the repair turn; any left make the report `low_quality`), and in `finalize`, which **enforces** it whatever the model answered: a missing score becomes the baseline; an unjustified score outside the band is clamped to `baseline ± anchor_band`; an unjustified score without a baseline becomes `null`. So the anchoring holds in every report that leaves the agent. The divergence's numbers must be stated by the items it cites (`grounding_problems`). The band is configuration, not a constant in the type (Project.md: nothing hard-coded), which is why the validator lives with the analyst rather than in a Pydantic validator of `SentimentReport`.
- **D3 Signals and sections.** Signals exactly `sentiment_level` (LONG positive / SHORT negative / FLAT neutral or thin), `sentiment_trend` (improving / deteriorating) and `contrarian` (an extreme, crowded reading: SHORT after extreme optimism, LONG after extreme pessimism, FLAT when not extreme). Summary sections in order: "Level vs trend:", "Divergence from price:", "Extremes and contrarian risk:", "Source quality:" (the brief's prompt list one to one) and "Score vs baseline:" (why the score sits where it does against the baseline). The model's own score is a field, never written in the text (it is a number no evidence states).
- **D4 Evidence and ids.** `sent:<SYM>:<day>:level` (the baseline: score, articles, total weight, window and half-life; its percentile in the stock's own last `series_days` sessions, their mean and standard deviation; "extreme" when the percentile is at or beyond `extreme_percentile`), `sent:<SYM>:<day>:trend` (the score `trend_short` and `trend_long` sessions ago and the changes; the high and low of the window with their dates; sessions with articles), `sent:<SYM>:<day>:series` (every `series_step`-th session of the daily series, oldest first, with its article count), `sent:<SYM>:<day>:price` (the stock's and the benchmark's simple return over the trend windows and the whole series window, beside the sentiment change over the same windows), `lexs:<SYM>:<day>` (the articles behind the baseline: how many, and the `articles_shown` with the most weight, each with its lexicon score and weight share), `news:<article_id>` (those articles, built by Stage 11's `to_evidence`: the same id and text as everywhere else), `soc:<SYM>:<day>:coverage` (social posts: disabled in the configuration, or how many, from which sources, the newest), `social:<post_id>` (a stored post, Stage 12), `si:<SYM>:<day>:unavailable` (the short-interest stub), `gap:<SYM>:<day>:<tool>`. Computed items are timed one microsecond before the decision cutoff (Stage 29's convention); articles and posts carry their own `available_at`. Dates in texts are New York dates.
- **D5 Tools** (`atlas.agents.tools.sentiment_tools`, settings `agents.sentiment`): `get_sentiment_series(symbol)` (D4's `sent:`, `lexs:` and `news:` items), `get_social_posts(symbol)` (the stock's stored posts of the last `social_lookback_days`, at most `social_limit`, when `data.sentiment.social.enabled`; otherwise only the coverage item saying they are off), `get_short_interest_proxy(symbol)` (the brief's stub: always the `si:…:unavailable` item; the backlog's paid short-interest adapter would replace it). The tools stay offered when social posts are off (a stable tool list keeps one prompt version); `prefetch` runs all three for the stock.
- **D6 Per-article scores through `DataView`.** The lexicon scores of the articles behind the baseline are not reachable today (only the aggregate). New `Sentiment.detail(symbol, as_of)` (Stage 12's aggregate rows: the chosen articles with `relevance`, `score` and `weight`) and `DataView.sentiment_detail(symbol)` (guarded, cached); `Sentiment.at` is computed from the same rows, so the shown scores and the baseline cannot disagree. A deliberate extension of Stage 12/13 files (recorded as a deviation from the brief's file list).
- **D7 No baseline (fail-safe path).** With no article in the window (baseline NaN) or no baseline at all (a `gap:` for `get_sentiment_series`), the report must say so in "Level vs trend:" (`says_no_news`), `sentiment_level` must be FLAT, the score `null` unless justified by the stock's articles or posts, and the confidence at most `no_baseline_confidence_cap` (0.2): `check_output` asks for it, `finalize` enforces the cap.
- **D8 Defaults** (`config/fund.yaml › agents.sentiment`): `series_days` 90 (the brief's 90d, sessions), `trend_short` 5, `trend_long` 20, `series_step` 5, `min_history` 20 (sessions with a score needed for a percentile), `extreme_percentile` 0.9, `anchor_band` 0.3, `articles_shown` 10, `social_lookback_days` 7, `social_limit` 20, `no_baseline_confidence_cap` 0.2. Percentile = (sessions below + half of the sessions equal, itself included) / sessions with a score.
- **D9 Recorded fixture.** AAPL as of 2024-05-01 (Stages 29–31's day). Slice: `news` and `news_sentiment` of AAPL from before the 90-session window's first lookback, `prices_daily` and `corporate_actions` of AAPL and SPY, `instruments`, `index_membership`. The Loughran-McDonald dictionary is licensed and never committed: the replay uses the committed test excerpt (`tests/fixtures/sentiment/lm_master_sample.csv`), and the stored `news_sentiment` scores of the slice override the excerpt's scores for every article; the main-lake vs slice comparison (full dictionary vs excerpt) proves the evidence is equal item by item.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Output contract (D1)
- Files: modify `src/atlas/core/types/research.py`, `src/atlas/core/types/__init__.py` · test `tests/unit/core/types/test_types_sentiment.py`
- [x] Failing tests: `ScoreDivergence` needs an explanation and at least one id; `SentimentReport` is an `AnalystReport`; scores in [-1, 1] or null, bools and NaN refused; JSON round trip; `cap_confidence` keeps the subclass; the citation check sees the divergence as a claim; the package exports them; the round-trip suite has samples
- [x] Run → FAIL · implement · run → PASS

### Task 2 — Per-article scores (D6)
- Files: modify `src/atlas/data/sentiment/aggregate.py`, `src/atlas/data/view.py` · tests `tests/unit/data/sentiment/test_sentiment_detail.py`, the DataView API test
- [x] Failing tests: `detail` rows = the aggregate's articles (same count, weights sum to the aggregate's weight, weighted mean = its score, row order independent), sorted by weight; empty without articles; a future article never shows; `DataView.sentiment_detail` guarded and cached; Stage 12's tests unchanged
- [x] Run → FAIL · implement · run → PASS

### Task 3 — Config `agents.sentiment` (D8)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml` · test `tests/unit/agents/research/test_sentiment_config.py`
- [x] Failing tests: defaults; bounds (`trend_short < trend_long < series_days`, `min_history <= series_days`, `extreme_percentile` in (0.5, 1), band in (0, 2], cap in [0, 1]); `fund.yaml` equals the defaults; every key commented; config docs tests green
- [x] Run → FAIL · implement · run → PASS

### Task 4 — Test world
- Files: create `tests/unit/agents/research/sentiment_world.py`, extend `conftest.py` · test `test_sentiment_world.py`
- [x] A clean lake: a stock with articles over ~100 sessions (positive, then turning negative, hand-computable lexicon scores with a tiny test lexicon), a stock with no news in the last 14 days but older news, a stock with no news at all, prices for the stock and the benchmark, stored social posts; a dirty copy adds rows known only after the as-of
- [x] A smoke test that the world builds and `DataView` reads it

### Task 5 — `get_sentiment_series`
- Files: create `src/atlas/agents/tools/sentiment_tools.py` · test `tests/unit/agents/research/test_sentiment_tools.py`
- [x] Failing tests: level item (score, articles, weight, percentile hand-computed, mean/std, "extreme" marking at both ends, "n/a" below `min_history`), trend item (values and changes, high/low with dates, n/a when the earlier session had no articles), series item (step, oldest first), price item (returns hand-computed, benchmark, missing prices say so), `lexs` + `news:` items (top by weight, shares, same text as `DataView.news`), no articles → baseline "none" texts; no news table / no lexicon → `DataError`; blocked symbol → `DataError`
- [x] Run → FAIL · implement · run → PASS

### Task 6 — `get_social_posts`, `get_short_interest_proxy`, `prefetch`, the `Tool`s
- Files: modify `sentiment_tools.py`, `src/atlas/agents/tools/__init__.py` docstring · tests `test_sentiment_tools.py`, `test_sentiment_tools_pit.py`
- [x] Failing tests: social off → one coverage item saying so; on → posts newest first, capped, coverage counts by source; none → count 0; short interest → the stub item; prefetch = series + social + short interest, a tool's `DataError` → its `gap:` item, a blocked symbol propagates; three `Tool`s (names, args, version 1); point in time: the dirty lake gives exactly the clean lake's evidence, every item at or before the cutoff
- [x] Run → FAIL · implement · run → PASS

### Task 7 — The validator, the prompt and `SentimentAnalyst`
- Files: create `src/atlas/agents/prompts/sentiment_analyst.j2`, `src/atlas/agents/research/sentiment.py`; modify `src/atlas/agents/research/__init__.py` · tests `tests/unit/agents/research/test_sentiment.py` (the brief's Verify file), golden `golden/sentiment_analyst_prompt.txt`
- [x] Failing tests: `anchoring_problems` (inside the band; on the edge; outside without / with an invalid / with a valid divergence; null score with a baseline; a score without a baseline); FakeLLM runs: golden prompt; every prefetched item in the prompt; the three tools offered; a cited, anchored report is `ok` and `baseline_score` is the true baseline; an out-of-band report gets the repair turn and, when repaired, passes; when not repaired it is `low_quality` and clamped; a justified divergence keeps its score; a divergence citing a computed item or a peer's article does not count; the no-baseline path (say so, FLAT, cap, null score); sections, signals, every number cited and grounded
- [x] Run → FAIL · implement · run → PASS

### Task 8 — Recorded live fixture (D9)
- Files: create `Planning/stages/stage-32-sentiment-analyst/artifacts/record_fixture.py`, `tests/fixtures/recorded/stage-32-sentiment-aapl-2024-05-01/` (`lake/`, `llm_cache.jsonl`, `expected_report.json`, `run.json`, `README.md`), `tests/unit/agents/research/recorded_sentiment.py`, `tests/unit/agents/research/test_sentiment_analyst_live.py` (marker `llm`)
- [x] Steps: `fixture` (main lake → slice) → `compare` (AAPL prefetch on the main lake with the full dictionary vs the slice with the excerpt, item by item, equal) → `live` (DeepSeek quick tier on a copy of the slice, cache `read_write`) → `export`
- [x] Failing replay test in `test_sentiment.py`: no keys, `OfflineProvider`, `replay_only`, the recorded report equals `expected_report.json`, citations ok, anchored, cost 0
- [x] Live test run once with the key (`-m llm -s`), output saved

### Task 9 — Docs and real-lake check
- Files: modify `docs/agents.md` ("The sentiment analyst"), `docs/data-limitations.md` (short interest, social posts off)
- [x] Docs tests green
- [x] Prefetch on the main lake (read-only) for several symbols and days (AAPL; a thinly covered name; a day before the news history; a crash day), output saved and read ([real-lake-check.txt](artifacts/real-lake-check.txt))

### Task 10 — Verification, audit, records, git
- [x] `uv run pytest tests/unit/agents/research/test_sentiment.py -q`, `uv run pytest -q`, `make check`, `make test-integration`, coverage of the new modules, mutation testing of the new modules (survivors classified)
- [x] Self-audit (`artifacts/audit-report.md`): every brief line against evidence, point in time, fail-safe paths, units, Rule 8 corners; fix findings test-first
- [x] `verification.md`, `worklog.md`, `PROGRESS.md` (status, handoff, Decisions log, Backlog)
- [x] Commit `stage-32: Sentiment analyst agent`, merge into `main`, re-run on the merged result, push, CI on the pushed commit
