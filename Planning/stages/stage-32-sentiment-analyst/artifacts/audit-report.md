# Stage 32 — audit report (2026-11-29)

Self-audit by the implementing chats (no reviewer subagent, the owner's standing preference;
parts 1–2 built Tasks 1–8, part 3 ran Task 9, the audit and the verification). Every brief line
against evidence, then point in time, fail-safe paths, units and the Rule 8 corners. Findings
that were defects were fixed test-first.

## The brief, line by line
| Brief | Evidence |
|---|---|
| Goal: crowd and news sentiment, its trend and its extremes (crowding, contrarian), anchored on the numeric lexicon baseline | `sentiment_tools` level / trend / series / price items (`test_sentiment_tools.py`), the contrarian rule (`contrarian_problems`, `test_contrarian_problems_unit`, `test_a_contrarian_call_on_a_reading_that_is_not_extreme_is_repaired`), the anchoring validator (below); real-lake check on 6 symbol/day cases (`real-lake-check.txt`) |
| Tool `get_sentiment_series` (daily decayed lexicon score, 90d, percentile) | Stage 12's decayed score per session over `series_days` 90 sessions, the mid-rank percentile in the stock's own history (n/a below `min_history` 20), mean, std, extremes; expected values computed from the definitions in the tests, not from the tool (`test_the_level_item_states_the_baseline_and_its_percentile` and the trend / series / price / articles tests) |
| Tool `get_social_posts` (if enabled) | off → one coverage item saying so; on → the stock's stored posts newest first, capped, counted by source (`test_social_posts_*`, `test_social_posts_reach_the_prompt_when_enabled`) |
| Tool `get_short_interest_proxy` (backlog stub returns "unavailable") | `short_interest` → `si:<SYM>:<day>:unavailable` (`test_short_interest_is_the_unavailable_stub`); a computed item, so it can never justify a divergence |
| Prompt: level vs trend, divergence from price, extremes (contrarian risk), quality of the sources | `sentiment_analyst.j2` v1, sections "Level vs trend:", "Divergence from price:", "Extremes and contrarian risk:", "Source quality:" (+ "Score vs baseline:") checked by `check_output`; golden prompt; the recorded report (read in full) covers each |
| Output `AnalystReport` | `SentimentReport(AnalystReport)` + `sentiment_score`, `baseline_score`, `divergence: ScoreDivergence` (`test_types_sentiment.py`, round-trip sample) |
| The LLM's score within ±0.3 of the baseline unless it justifies the difference with cited evidence (validator) | `anchoring_problems` (band `agents.sentiment.anchor_band` 0.3; justifier = the stock's own `news:` / `social:` item shown by the prefetch) in `check_output` (repair turn, then `low_quality`) **and** enforced in `finalize` (missing → baseline, unjustified outside → nearest band edge, unjustified without baseline → null, unjustified divergence dropped). Tests: `test_anchoring_problems_*`, `test_a_score_on_the_edge_of_the_band_is_anchored`, `test_an_unrepaired_out_of_band_score_is_low_quality_and_clamped`, `…_below_the_band_is_clamped_to_its_lower_edge`, `test_a_divergence_citing_a_computed_item_is_dropped_and_the_score_clamped`, `test_a_divergence_citing_another_stocks_article_does_not_count`, `test_every_report_that_leaves_the_agent_is_anchored` (24 model answers: 8 scores × no, an invalid and a valid divergence) |
| Acceptance: the validator enforces anchoring; tests pass offline | the tests above run offline with `FakeLLM`; the recorded AAPL run replays with no key, no lake and no provider call (`test_the_recorded_aapl_run_replays_offline`, anchored on the exact baseline); brief Verify TBD |
| Files: `src/atlas/agents/research/sentiment.py`, prompt, tests | present; deviations (plan D6 and the worklog): `core/types/research.py`, `core/config.py`, `config/fund.yaml`, `data/sentiment/aggregate.py`, `data/view.py`, `agents/tools/sentiment_tools.py`, docs |

## Point in time
- Every number comes through `DataView`. `test_sentiment_tools_pit.py`: the dirty lake (articles, posts and a bar known only after the as-of) gives exactly the clean lake's evidence for every tool; every item is at or before the cutoff. `DataView.sentiment_detail` joined the DataView PIT suite (leak, guard, blocked, read-only; Task 2).
- Computed items are timed at cutoff − 1 µs; articles and posts carry their own `available_at`. The real-lake check found no item after the cutoff in any of the 6 cases (incl. the crash day and the days around the start of the news history).
- The fixture slice is built from rows known at the as-of only, and the main lake with the full dictionary equals the slice with the excerpt on 17 of 17 items (`record-compare.txt`, again after the audit `record-compare-2.txt`).

## Fail-safe and honesty
- A blocked symbol fails the run (`DataError`, a `failed` trace, no report): tested for the run and for every tool.
- No baseline (no article in 14 days, no news table, no lexicon): the report must say so in "Level vs trend:", `sentiment_level` FLAT, score null unless justified, confidence ≤ 0.2; `finalize` enforces the cap and the null score even when the repair fails. A missing lexicon is a `gap:` item and a logged warning (`sentiment.baseline_unavailable`), never a silent 0.
- `baseline_score` is set by the agent, never taken from the model. A divergence left in a report is always a justified one.
- The live test accepts `low_quality` (as Stage 31's, re-audit R7): it asserts the anchoring, which `finalize` guarantees either way; `ok` additionally asserts every number cited.

## Units
- Scores on the lexicon scale [-1, 1] (docstrings of `SentimentReport`, `SentimentReading`, `fmt_score`); `anchor_band` in score points; percentiles as fractions in (0, 1] in code, whole numbers in texts; returns simple, shown in percent; windows in sessions (`series_days`, `trend_*`) or calendar days (`lookback_days`, `social_lookback_days`), named in the config comments.

## Findings
- **A1 (fixed, real-lake check)** Before the first price bar (main lake: 2015-01-02) the price item said "returns to the last bar, 2014-12-31", a bar that does not exist. Now "the last bar" only when the stock's (and the benchmark's) last known return is the window's last session; each one's own last bar otherwise; "no daily return of X is known in the window" without any (2 tests). The AAPL 2024-05-01 text is unchanged.
- **A2 (fixed)** The `get_sentiment_series` description, sent with every request, said "the last 90 sessions" although the window is a setting; now "its recent daily history" (test: no description names a number). The fixture was recorded again (17 of 17 items still equal; `ok`, 2 calls, USD 0.0020).
- **A3 (recorded → Backlog, Stage 29's shared check)** In a live probe the model cited articles for their lexicon scores without the `lexs` item that states them; the grounding check rightly refused, but its repair message quotes only the first 100 characters of the sentence and does not name the number at fault, so the repair failed (`low_quality`, still anchored). Naming the ungrounded numbers would help every analyst; it changes the repair texts and so the recordings of Stages 29–31.
- **A4 (recorded → Backlog, Stages 11/12)** Relevance comes from the vendor's tags: off-topic articles (2020-03-16: Starbucks and Nike store closures, 6% and 5% of AAPL's weight) and multi-ticker memos whose headline names the ticker (relevance 1.0) carry weight. `docs/data-limitations.md` item 10. The analyst may depart from the baseline by citing such articles, which is the brief's design; the live models did point at them ("only tangentially about Apple").
- **A5 (recorded)** The percentile is against the stock's own 90 sessions only; a thin name whose articles all score 0 sits at percentile 50 with std 0 (VRSN 2024-05-01). A cross-sectional percentile is in the Backlog (`docs/data-limitations.md` item 11).
- **A6 (recorded)** Social posts are off by default and no post history has been stored, so backtests read the crowd through the news alone; short interest is a stub (both in `docs/data-limitations.md` items 8–9 and the Backlog's paid adapters).
- **A7 (checked, no change)** The hand-off's open question: `prefetch` is recomputed in `check_output` and `finalize`. On the main lake a repeat prefetch takes 0.00 s (DataView caches the reads; first one 2–3 s with the view).
- **A8 (checked, no change)** The prompt's example tag is a fixed `[E:sent:AAA:2024-02-29:level]`, as Stage 31's fixed example; it names no real id of the run.
- **A9 (recorded → Backlog, Stage 35)** The checkpoint serializer's allow-list needs `SentimentReport` and `ScoreDivergence` when the analysts are wired into the graph (with Stage 31's `NewsReport` line).
- Mutation findings: TBD

## Coverage and mutation
TBD

## Residual risk
The model's reading of the articles (whether a divergence is warranted) is not testable offline beyond structure, citations and grounding; the validator only guarantees that a departure cites the stock's own articles or posts and states numbers its evidence holds. The two recorded reports and the three live probes were read and are sound. A re-recording gives another answer.
