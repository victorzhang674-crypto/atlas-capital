# Recorded research run: XOM, 2024-05-01 (Stage 36, part 7)

The whole research team (five analysts, the bull / bear / red-team debate, the Research Director)
recorded live on XOM as of 2024-05-01, kept so tests and CI replay it with no main
lake, no API key and no provider call (`tests/unit/agents/thesis/test_director_recorded_team.py`;
`atlas research XOM --date 2024-05-01 --replay`). `bundle.json` names a folder per
analyst and the debate folder, all inside this bundle; each holds its lake slice (`lake/slice.json`
lists the rows), its share of the team's LLM cache (`llm_cache.jsonl`, entries copied unchanged from
the live run's export) and the report or transcript it returned.

| Path | What |
|---|---|
| `fundamental/` | fundamental analyst (Stage 29 recipe, part 7 fix): every `fundamentals_facts` row of the GICS sector's members, their prices and actions since 2017, the stock's `filing_text` filed since 2023 |
| `technical/` | technical analyst (Stage 30 recipe): every member's prices since 2021-10-01 (byte-identical to Stage 30's AAPL slice), `regime.json` (`regime_at` on the main lake) |
| `news/` | news analyst (Stage 31 recipe): the sector's news, events, macro events and earnings reactions, prices, actions |
| `sentiment/` | sentiment analyst (Stage 32 recipe): the stock's news since 2023-11-01 and the stored lexicon scores of exactly those articles; replayed with the committed excerpt `../sentiment/lm_master_sample.csv` (the stored scores override it) |
| `quant/` | quant analyst (Stage 34 recipe): the stock and SPY since 2023, `quant/` the day's `QuantInputs` (`load_quant_inputs` on the main lake) |
| `debate/` | the debate (Stage 35): its cache only (it reads no market data) |
| `lake/` | the Director's slice (stock and SPY since 2019, Stage 36 recipe; part 7: the stock's news since 2023-11-01 and their stored scores, for `sentiment_score`) |
| `llm_cache.jsonl` | the Director's cache entries |
| `expected_thesis.json`, `thesis.txt` | the thesis the run published, and its text rendering |
| `run.json` | what the run recorded: provider, model, settings, every agent's status, calls and cost, the criterion |

**Recorded** 2026-12-06 with `Planning/stages/stage-36-research-director/artifacts/record_bundles.py`
(steps `build`, `compare`, `live XOM p7-lexicon`, `caches`, `replay`) on the main lake read only,
with the Loughran-McDonald dictionary: 19 LLM calls, USD 0.0470, 113.1 s; the
Director 2 call(s), status `ok`.

**Faithful to the main lake.** Before recording, each analyst's first request on these slices was
byte-identical (same cache key) to the one on the main lake (`compare`); after it, the replay hits the
cache for every call at cost 0 and gives the live run's thesis and entry price (`replay`).

**Pre-registered criterion** (stage `worklog.md`, D13), met by the 2026-12-06 recording and by each
re-recording below: (a) True, (b) True (21 days, 0 unknown), (c) True, (d) cost within
`llm.budgets`. Thesis of 2026-12-06: LONG, p10 -12.0% / p50 +3.0% / p90 +16.0%, conviction 0.50,
debate balance +1.00, 3 kill criteria.

**Debate and Director recorded again** 2026-12-07 (Phase 4 checkpoint, Tier 2 item 1: low-quality inputs visible to the debate and the Director, and discounted) with `record_bundles.py relive XOM p4-lowq`, on this bundle: every analyst replayed its recorded cache (`replay_only`, 9 calls, all hits, cost 0; the reports were unchanged), and the debate and the Director went live (10 calls, USD 0.0377). The transcript named the input it discounted: fundamental_analyst (`low_quality`). Thesis: FLAT, p10 -5.0% / p50 +0.0% / p90 +5.0% over 21 sessions, conviction 0.15, debate balance +0.00, 2 kill criteria; the bundle then held 19 calls, USD 0.0482.

**Recorded again** 2026-12-10 (Phase 4 checkpoint, Tier 3 (Codex A4/A5): the shared grounding check binds each number to its sign, unit, scale and metric label, reads quarter labels as periods, and names every number at fault in the repair turn) with `record_bundles.py rerecord XOM p4-a4a5`, on this bundle, pre-registered in the stage `worklog.md` (one run, no re-roll). The fundamental and sentiment analysts replayed their first answers and made their new repair turn live; the other analysts replayed their recorded caches (all hits, cost 0); the debate and the Director went live. 12 live calls, USD 0.0789, 139.2 s; the bundle now holds 19 calls. Reports changed: fundamental_analyst (its new repair turn passes; the sentiment repair returned the same report). Every analyst ends `ok` (before: fundamental `low_quality`); the transcript names the inputs it discounted: none. Thesis: **LONG**, p10 -7.0% / p50 +2.0% / p90 +14.0% over 63 sessions, conviction 0.45, debate balance +0.45, 3 kill criteria. The criterion above was met again (`run.json › criteria`, `rerecorded`).

**Re-recording** gives another answer (the models are not deterministic); any change to a prompt,
a tool or the evidence texts changes a request, so the replay fails with a `CacheMiss` until the
bundle is recorded again.
