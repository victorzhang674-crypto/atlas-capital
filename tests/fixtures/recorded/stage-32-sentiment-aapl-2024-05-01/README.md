# Recorded run: sentiment analyst, AAPL, 2024-05-01 (Stage 32)

A live run of `SentimentAnalyst` (Stage 32) on AAPL as of 2024-05-01 (decision time 08:00 New
York), kept so later stages and CI can replay it with no main lake, no API key and no provider
call (`tests/unit/agents/research/test_sentiment.py::test_the_recorded_aapl_run_replays_offline`;
helpers `tests/unit/agents/research/recorded.py` and `recorded_sentiment.py`).

| Path | What |
|---|---|
| `lake/` | The lake slice the run read, built by `Planning/stages/stage-32-sentiment-analyst/artifacts/record_fixture.py fixture`, rows known at the as-of only: AAPL's `news` since 2023-11-01 (the 90-session history starts 2023-12-20; its first session needs 14 days of articles and 48 hours of de-duplication context) and the stored `news_sentiment` scores of exactly those 2,103 articles, `prices_daily` and `corporate_actions` of AAPL and SPY (the benchmark) since 2023-01-01, `instruments` and `index_membership` whole. `lake/slice.json` lists the symbols, the `since` of each table and the row counts (0.76 MB). |
| `llm_cache.jsonl` | The run's two LLM cache entries, `atlas llm cache export` (the first answer and the repaired one) |
| `expected_report.json` | The `SentimentReport` the run returned |
| `run.json` | What the run recorded: provider, model, prompt version, status, calls, cited ids, tokens, cost |

**Recorded** 2026-11-29 with the stage's `record_fixture.py` (steps `fixture`, `compare`, `live`,
`export`; output in that folder's `record-*.txt`), and recorded again the same day after the
audit (A2: the `get_sentiment_series` description no longer names the 90-session window, a
setting; `record-compare-2.txt`, `record-live-2.txt`, `record-export-2.txt`): DeepSeek
`deepseek-flash` (quick tier, `openai_compatible`), prompt `sentiment_analyst.j2@v1` with the
three tools at v1; status `ok`, two LLM calls (the first answer wrote the baseline "+0.10" in
"Score vs baseline:" without its tag; the grounding check asked for it and the repair fixed it),
4,200 input + 6,272 cached input + 2,312 output tokens, USD 0.0020. Baseline +0.104 (104
articles, percentile 98 of 90 sessions: an extreme high), score +0.05 (inside the band of 0.3),
contrarian SHORT.

**The lexicon.** The Loughran-McDonald dictionary is licensed and never committed. The replay
builds the committed test excerpt (`tests/fixtures/sentiment/lm_master_sample.csv`), and the
slice's stored `news_sentiment` scores (computed on the main lake with the full dictionary,
Stage 12) override its score for every article. AAPL's prefetch gives the same 17 evidence
items on the main lake with the full dictionary and on this slice with the excerpt
(`record-compare.txt` and `record-compare-2.txt`: 17 of 17 equal).

**Recorded again** 2026-12-10 (Phase 4 checkpoint, Tier 3 (Codex A4/A5): the shared grounding check binds each number to its sign, unit, scale and metric label, reads quarter labels as periods, and names every number at fault in the repair turn), inside the AAPL team run `Planning/stages/stage-36-research-director/artifacts/record_bundles.py rerecord AAPL p4-a4a5` (pre-registered in the Stage 36 `worklog.md`; log `phase4-checkpoint-tier3-rerecord-aapl.txt` in that folder). The first answer of 2026-11-29 replayed from this fixture (the same request, a cache hit); the new check's repair message named the number at fault ("+0.10" in "Score vs baseline:", not stated by the item cited in that sentence), so the repair turn changed and went live. Status `ok`, two LLM calls (the first answer and the new repair turn), 4,209 input + 6,272 cached input + 2,349 output tokens, USD 0.0030 for both entries (the repair turn USD 0.0019). `llm_cache.jsonl`, `expected_report.json` and `run.json` were rewritten from that run (`record_bundles.py caches`, `replay`); the prompt and tool versions are unchanged.

**Re-recording** gives another answer (the model is not deterministic) and needs a new
`expected_report.json`; any change to the prompt template, a tool (its `version`) or the
evidence texts changes the request, so the replay test fails with a cache miss until the
fixture is recorded again.
