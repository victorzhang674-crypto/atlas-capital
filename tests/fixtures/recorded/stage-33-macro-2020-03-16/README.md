# Recorded run: macro economist, 2020-03-16 (Stage 33)

A live run of `MacroEconomist` (Stage 33) as of 2020-03-16 (decision time 08:00 New York), the
Monday after the Fed's Sunday cut to zero (2020-03-15, 17:00 New York) in the COVID crash. It is
kept so later stages and CI can replay it with no main lake, no API key and no provider call
(`tests/unit/agents/research/test_macro.py::test_the_recorded_2020_03_16_run_replays_offline`;
helpers `tests/unit/agents/research/recorded.py` and `recorded_macro.py`).

| Path | What |
|---|---|
| `lake/` | The rows the run read, built by `Planning/stages/stage-33-macro-economist/artifacts/record_fixture.py fixture`, known at the as-of only: `macro_observations` of the 22 dashboard series observed since 2008-01-01 (the 10-year z-scores, the YoY a year before them, the 12-month changes), `macro_series` and `macro_events` whole, `prices_daily` and `corporate_actions` of the 30 macro ETFs since 2019-06-01, market-wide `news` (untagged, or tagged SPY/QQQ) since 2020-02-29 (the tool's longest lookback plus 48 hours of de-duplication context), `instruments` and `index_membership` whole (the sectors of the S&P 500 members). `lake/slice.json` lists the `since` of each table and the row counts (1.18 MB). |
| `regime.json` | The day's `RegimeState`, `regime_at` on the main lake (CRISIS / DOWN, stress flag ON, risk scalar 0.25, VIX 57.83). Its inputs (every member's prices since 2015, the FRED vintages) are far too large for a fixture, so the replay passes it as `inputs["regime"]`, as the fund graph does. |
| `llm_cache.jsonl` | The run's one LLM cache entry (`atlas llm cache export`) |
| `expected_report.json` | The `MacroOutlook` the run returned |
| `run.json` | What the run recorded: provider, model, prompt version, status, calls, cited ids, tokens, cost |

**Pre-registered** before anything was recorded (plan.md D15): "low risk appetite" means
`risk_appetite <= 0.3`.

**Recorded** 2026-11-30 with the stage's `record_fixture.py` (steps `regime`, `fixture`,
`compare`, `live`, `export`; output in that folder's `fixture/`): DeepSeek `deepseek-v4-pro`
(deep tier, thinking on, `openai_compatible`), prompt `macro_economist.j2@v2` with the five
tools at v1; status `ok`, one LLM call, no tool call, 11,404 input + 9,700 output tokens (7,219
of them reasoning), USD 0.053, 128 s. Risk appetite **0.25**, no stress override; asset views
UUP and SHY LONG, XLE SHORT, SPY FLAT; sector tilts from Energy -1.0 to Consumer Staples +0.7.

Earlier attempts, kept in the stage's `artifacts/fixture/`: with the old 8,000-token cap the
deep model spent every output token on reasoning (fixed by the per-tier limits, Stage 33 D16);
with prompt v1 the run was `low_quality` (risk appetite also 0.25) because the model wrote two
dates in words, which the grounding check reads as untagged numbers (v2 asks for YYYY-MM-DD).

**Equal to the main lake.** The `compare` step built the prefetch on the main lake and on this
slice with the same regime: 99 of 99 evidence items equal, and the prompt's ETF and sector lists
equal. The ICE BofA spreads show "no value known" on both (FRED keeps three years).
