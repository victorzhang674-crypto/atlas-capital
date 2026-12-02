# Recorded run: quant analyst, AAPL, 2024-05-01 (Stage 34)

A live run of `QuantAnalyst` (Stage 34) on AAPL as of 2024-05-01 (decision time 08:00 New York),
kept so later stages and CI can replay it with no main lake, no API key and no provider call
(`tests/unit/agents/research/test_quant.py::test_the_recorded_aapl_run_replays_offline`; helpers
`tests/unit/agents/research/recorded.py` and `recorded_quant.py`).

| Path | What |
|---|---|
| `quant/` | The day's `QuantInputs` (`QuantInputs.save`), built by `load_quant_inputs` on the main lake in 16.7 s: the Stage 22 multi-factor alpha (494 S&P 500 names scored, fixed weights quality 0.62 and reversal 0.38, 21-session horizon) and its cleaned component z-scores, the stored Stage 19 risk model of 2024-04-30 (518 names of which 488 stocks, 20 factors), its factor returns 2017-01-03..2024-04-30 (1,843 sessions), the Stage 23 pairs snapshot (18 pairs); nothing missing. 0.52 MB. The fund graph builds this once per day and passes it as `inputs["quant"]`; the cross-sections the tools rank on (alpha rank, momentum-exposure percentile, pairs) are in it, so the lake slice needs only the one name. |
| `lake/` | The lake slice the run read: `atlas data slice --symbols AAPL,SPY --as-of 2024-05-01 --since 2023-01-01 --tables corporate_actions,earnings_reactions,index_membership,instruments,prices_daily` (rows known at the as-of only; `lake/slice.json` lists the row counts; 0.05 MB). With the inputs given, the prefetch reads through the view only the instrument, its membership, its earnings reactions (PEAD) and the rows the Stage 13 quality report behind `view.blocked` reads. |
| `llm_cache.jsonl` | The run's LLM cache entry, `atlas llm cache export` (one request and its answer) |
| `expected_report.json` | The `AnalystReport` the run returned |
| `run.json` | What the run recorded: provider, model, prompt version, status, calls, cited ids, tokens, cost |

**Recorded** 2026-12-02 with `Planning/stages/stage-34-quant-analyst/artifacts/record_quant.py`
(steps `inputs`, `fixture`, `compare`, `live`, `export`; output in that folder's `fixture-*.txt`
and `live-run.txt`): DeepSeek `deepseek-flash` (quick tier, `openai_compatible`), prompt
`quant_analyst.j2@v1` with the four tools at v1; status `ok`, one LLM call, 3,447 input + 1,180
output tokens, USD 0.0012, 9.3 s.

**Pre-registered criterion** (written in the stage's `worklog.md` before recording): the report
passes the exact-number validator with status `ok` and no fallback. Met by the first answer: no
problems, no misstated number in the summary or in any of the five risks, the model's own
summary, the deterministic signals (quant_score LONG 0.60, factor_risk_notes FLAT 0.47,
crowding_flag FLAT 0.00).

**Source rows.** Read-only from the main lake (S&P 500 since 2015, Stage 14). AAPL's prefetch
gives the same 6 evidence items on the main lake and on this slice with the same inputs
(`fixture-compare.txt`: 6 of 6 equal).

**Re-recording** gives another answer (the model is not deterministic) and needs a new
`expected_report.json`; any change to the prompt template, a tool (its `version`) or the
evidence texts changes the request, so the replay test fails with a cache miss until the
fixture is recorded again.
