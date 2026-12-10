# Recorded research run: AAPL, 2024-05-01 (Stage 36, part 7)

The whole research team (five analysts, the bull / bear / red-team debate, the Research Director)
recorded live on AAPL as of 2024-05-01, kept so tests and CI replay it with no main
lake, no API key and no provider call (`tests/unit/agents/thesis/test_director_recorded_team.py`;
`atlas research AAPL --date 2024-05-01 --replay`). `bundle.json` names a folder per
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
(steps `build`, `compare`, `live AAPL p7-lexicon`, `caches`, `replay`) on the main lake read only,
with the Loughran-McDonald dictionary (analysts; the debate and the Director were recorded again, below): the team's 16 LLM calls, USD 0.0720 in all; the re-run took 141.3 s; the
Director 1 call(s), status `ok`.

**Faithful to the main lake.** Before recording, each analyst's first request on these slices was
byte-identical (same cache key) to the one on the main lake (`compare`); after it, the replay hits the
cache for every call at cost 0 and gives the live run's thesis and entry price (`replay`).

**Pre-registered criterion** (stage `worklog.md`, D13): (a) True, (b) True (21 days,
0 unknown), (c) True, (d) cost within `llm.budgets`. Thesis: LONG,
p10 -10.0% / p50 +5.0% / p90 +18.0%, conviction
0.55, debate balance +1.00, 3 kill criteria.

**Recorded again** 2026-12-10 (Phase 4 checkpoint, Tier 3 (Codex A4/A5): the shared grounding check binds each number to its sign, unit, scale and metric label, reads quarter labels as periods, and names every number at fault in the repair turn) with `record_bundles.py rerecord AAPL p4-a4a5`, on this bundle: the analysts technical_analyst, sentiment_analyst replayed their first answers and made their new repair turn live, the other analysts replayed their recorded caches (all hits, cost 0), and the debate and the Director went live (10 live calls in all, USD 0.0720). Reports changed: technical_analyst, sentiment_analyst. The transcript names the inputs it discounted: none.

**Re-recording** gives another answer (the models are not deterministic); any change to a prompt,
a tool or the evidence texts changes a request, so the replay fails with a `CacheMiss` until the
bundle is recorded again.
