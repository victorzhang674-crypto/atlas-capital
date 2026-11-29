# Stage 32 — audit report (re-audit of the whole stage, 2026-11-29)

The owner asked, after part 3 stopped on the usage limit: "please re-audit the entire stage."
This report replaces the draft the part 3 chat left. It was written in the part 4 chat from a
fresh read of the code, the tests, the fixture and the records; every earlier claim (the draft,
the worklog, the hand-offs) was treated as unverified and checked again, or is marked as not
re-checked. Inline, no reviewer subagent (the owner's standing preference). Defects were fixed
test-first; the raw output is in this folder.

## What was read
- Every line of the stage's source diff `97e3c69..HEAD` outside `Planning/` (27 files): the
  analyst (`research/sentiment.py`), the tools (`tools/sentiment_tools.py`), the prompt, the
  contract (`core/types/research.py`), the config (`core/config.py`, `config/fund.yaml`), the
  Stage 12/13 edits (`data/sentiment/aggregate.py`, `__init__.py`, `data/view.py`), the docs,
  and all the stage's tests and the test world.
- The brief, `plan.md` D1–D9 and the part 2/3 refinements (worklog), the three hand-offs, the
  draft audit report.
- What the tools rely on: `Sentiment.daily` (exactly `days` sessions to the last session at or
  before the as-of), `DataView.returns` (blocked symbols have no column), `AsOf.for_session`
  (decision time 08:00 New York), Stage 11's relevance (always > 0, so no weight is 0), Stage
  12's `Social.evidence` ids (`social:<post_id>`), the shared `checks` module.
- The recorded fixture: `expected_report.json` (read in full), `run.json`, `README.md`, the two
  requests in `llm_cache.jsonl`.

## The brief, line by line
| Brief | Evidence (re-run in this chat) |
|---|---|
| Goal: crowd and news sentiment, its trend and its extremes (crowding, contrarian), anchored on the numeric lexicon baseline | Level, trend, series and price items (`test_sentiment_tools.py`, expected values computed from the definitions and Stage 12's daily series, not from the tool); the contrarian rule (`contrarian_problems`, `test_contrarian_problems_unit`, `test_a_contrarian_call_on_a_reading_that_is_not_extreme_is_repaired`); the anchoring validator (below) |
| Tool `get_sentiment_series` (daily decayed lexicon score, 90d, percentile) | Stage 12's score at each of the last `series_days` (90) sessions' cutoffs, the as-of day's being the baseline itself; mid-rank percentile in the stock's own history, n/a below `min_history` (20) scored sessions (`test_the_level_item_states_the_baseline_and_its_percentile`, `test_no_percentile_below_the_minimum_history`) |
| Tool `get_social_posts` (if enabled) | off → one coverage item saying so; on → the stock's stored posts of the last 7 days, newest first, capped at 20, counted by source (`test_social_posts_*`, `test_social_posts_reach_the_prompt_when_enabled`) |
| Tool `get_short_interest_proxy` (backlog stub returns "unavailable") | always `si:<SYM>:<day>:unavailable` (`test_short_interest_is_the_unavailable_stub`); a computed item, so it can never justify a divergence |
| Prompt: level vs trend, divergence from price, extremes (contrarian risk), quality of the sources | `sentiment_analyst.j2` v1: the four sections plus "Score vs baseline:", required in order by `check_output`; golden prompt; the recorded report covers each |
| Output `AnalystReport` | `SentimentReport(AnalystReport)` + `sentiment_score`, `baseline_score`, `divergence` (`test_types_sentiment.py`, round-trip sample) |
| Score within ±0.3 of the baseline unless justified with cited evidence (validator) | `anchoring_problems` in `check_output` (repair turn, then `low_quality`) and enforced in `finalize`: `test_anchoring_problems_*`, `test_a_score_on_the_edge_of_the_band_is_anchored`, `test_an_unrepaired_out_of_band_score_is_low_quality_and_clamped`, `…_below_the_band_is_clamped_to_its_lower_edge`, `test_a_divergence_citing_a_computed_item_is_dropped_and_the_score_clamped`, `test_a_divergence_citing_another_stocks_article_does_not_count`, `test_every_report_that_leaves_the_agent_is_anchored` (24 model answers) |
| Acceptance: the validator enforces anchoring; tests pass offline | all of the above run offline with `FakeLLM`; the recorded run replays with no key, no lake and no provider call (`test_the_recorded_aapl_run_replays_offline`); brief Verify in `verification.md` |
| Files: `research/sentiment.py`, prompt, tests | present; deviations from the file list (plan D6): `core/types/research.py`, `core/config.py`, `config/fund.yaml`, `data/sentiment/aggregate.py` and `__init__.py`, `data/view.py`, `agents/tools/sentiment_tools.py`, docs |

## Plan decisions against the code
- **D1** contract: as planned. `baseline_score` is replaced by `finalize` in every path (also when the model wrote one).
- **D2** validator: as planned, with the part 2 refinements (an unjustified divergence is a problem even inside the band and is dropped by `finalize`; the clamp needs no [-1, 1] bound: an unjustified score beyond the band is itself in [-1, 1], so the band's edge lies between it and the baseline). Justifiers are the stock's own `news:` and `social:` items shown by the prefetch, which for articles means the `articles_shown` (10) with the most weight: an article outside that list cannot justify a divergence. Stricter than the brief, deliberately (the model can only judge what it was shown).
- **D3** signals and sections: as planned; `sentiment_trend` is not checked against the trend item (interpretation, as in Stages 29–31).
- **D4/D5** evidence and tools: as planned. One stale piece of text and code found (`_ago`'s "no history" branch, below).
- **D6** `Sentiment.detail`: computed from the same chosen rows as `at` (`_chosen`), with the same weights (`decay_weights`, now also used by `decayed_sentiment`); Stage 12's results unchanged (its tests pass).
- **D7** no baseline: as planned (`says_no_news` on "Level vs trend:", FLAT, null score unless justified, confidence ≤ 0.2; `finalize` enforces the cap and the null score).
- **D8** defaults: as planned, plus the new lower bound on `anchor_band` (R2).
- **D9** fixture: as planned; the fixture's request is still the current one (below).

## Point in time
- Every number comes through `DataView` (`sentiment`, `sentiment_daily`, `sentiment_detail`, `returns`, `social`); no `datetime.now`, no network, no `print` in the new modules.
- `test_sentiment_tools_pit.py`: on the dirty lake (an article 30 minutes after the cutoff, a later bar, a later post, all with social posts on) every tool's evidence equals the clean lake's, for every symbol; no item is timed after the cutoff; a later view does read the later rows (the test is not vacuous).
- New in this re-audit: `test_an_edit_shows_only_once_it_is_known` — an article edited after the cutoff shows its original headline and score in `Sentiment.detail` (the rows behind the `lexs:` and `news:` items), and only the edit once it is known (Cursor audit H1's versions reach the analyst correctly).
- Price windows: returns run to the last bar known at 08:00 (the previous close), the sentiment change from the cutoff k sessions back to today's cutoff; both span the same overnight-to-overnight interval.
- The fixture slice holds rows known at the as-of only; the main lake with the full dictionary equals the slice with the excerpt on 17 of 17 items (`record-compare-2.txt`, not re-run here: the evidence texts it compared are unchanged, see R1).

## Fail-safe and honesty
- A blocked symbol fails the run (`DataError`, a `failed` trace, nothing spent): tested for the run and each tool. A blocked benchmark is not fatal: its returns are "n/m" and the item says "no SPY return is known" (new test, below).
- No news table, no lexicon, no article in the window: a `gap:` item or the "none" level text, the no-baseline rules, `sentiment.baseline_unavailable` logged; never a silent 0.
- Every report that leaves the agent is anchored and carries the exact baseline; a `divergence` left in a report is always a justified one.
- The live test accepts `low_quality` (as Stage 31's, re-audit R7); it asserts the anchoring, which `finalize` guarantees either way.

## Units and floats
- Scores on [-1, 1] (docstrings of `SentimentReport`, `SentimentReading`, `fmt_score`); `anchor_band` in score points; percentiles as fractions in code, percent in texts; returns simple, in percent in texts; windows in sessions (`series_days`, `trend_*`) or calendar days (`lookback_days`, `social_lookback_days`).
- Band slack `SCORE_SLACK` 1e-9 (a score exactly on `baseline ± band` passes); the band in messages is rounded inwards; `1 - p >= high` for the low side (0.1 is low at 0.9). The percentile display was not consistent with these (R1).

## Findings
- **R1 (defect, fixed test-first)** A percentile written as a whole number could read across the extreme threshold. Python's `round` gave "90" for 89.506 (145 of 162 half-ranks) and "92" for exactly 92.5 (half to even), so the level item could say "percentile 90 … not extreme" while its own rule says "at or above percentile 90" is extreme; the contrarian repair message then told the model "percentile 90, so FLAT", and with a non-round `extreme_percentile` (0.925) the bound itself was written "92". On the test world AAA's 8.3 against a bound of 8 (threshold 0.92) read "percentile 8 … not extreme". Now `fmt_percentile` writes a whole number unless that number would sit on the other side of the bound, then with as many decimals as needed (89.5; 80.99 when "81" and "81.0" both cross), and `percentile_bounds` writes the bounds exactly ("92.5", "7.5"); the level item, the contrarian messages and the prompt use them, and `SentimentReading.shown` carries the written value so the item and the messages cannot differ. Tests: `test_a_shown_percentile_never_reads_across_the_threshold` (11 cases), `test_the_percentile_bounds_are_written_exactly`, `test_the_level_item_never_contradicts_its_extreme_label`, `test_non_round_extreme_bounds_reach_the_prompt`, a case in `test_contrarian_problems_unit` (all red first). AAPL 2024-05-01's text is unchanged (percentile 98, bounds 90/10), so the recorded request is too.
- **R2 (defect, fixed test-first)** The band in the repair messages ran past the scale: a baseline of +0.90 gave "give your score in [+0.60, +1.20]", inviting a score the schema refuses (thin names with one or two articles do sit near ±1). Now cut to [-1, 1]. And with an `anchor_band` below 0.01 (the settings allowed any band > 0) the inward-rounded two-decimal band could be empty ("[+0.11, +0.10]"): `anchor_band` now needs at least 0.01, the least for which a two-decimal band always holds a score. Tests: `test_the_band_in_the_messages_stays_on_the_scale`, `test_the_narrowest_band_still_names_a_score` (8 baselines; red at ±1), `{"anchor_band": 0.009}` refused, 0.01 kept.
- **R3 (missing test, added)** Plan Task 2 says the `detail` rows are "row order independent", and the hand-off noted no test showed it. `test_detail_does_not_depend_on_the_row_order` (3 shuffles, ties included) passed at once: the sort key (weight, then newest, then id) is total.
- **R4 (dead code, removed)** `_ago`'s "n/a (no history)" branch could never run: `Sentiment.daily` returns exactly `series_days` sessions, so the history always holds `series_days` rows, and the config forces every window below that. Removed (coverage showed it as the only unreached lines with R5's paths); the docstring says why the row exists.
- **R5 (untested paths, tests added)** A blocked benchmark (no column in `DataView.returns`), the benchmark's own price item with its last bars missing, and `_reading` passing a blocked symbol's `DataError` through had no test. Three tests added (`test_a_blocked_benchmark_says_so`, `test_the_benchmarks_own_item_names_its_last_bar`, `test_the_contrarian_reading_never_hides_a_blocked_symbol`); coverage of the new modules is now 100%.
- **A1, A2 (part 3, re-checked)** The price item before the first bar and the description without a setting: the fixes and their tests are in place and pass; the re-recording after A2 is the fixture in the repo (its replay passes with `replay_only`, which fails on any request change).
- **A3 (Backlog, reason corrected)** The shared grounding repair message (`checks.grounding_problems`, Stage 29) quotes each sentence cut at 120 characters and does not name the number at fault, so in a live probe the model did not find it and the run ended `low_quality` (still anchored). The draft said a fix would change "the recordings of Stages 29–31"; checked: the Stage 29 and 31 recordings hold one call each (no repair), while Stage 30's and this stage's each hold a grounding repair, so a new message text would make those two replays miss and both would need re-recording. A change to a Stage 29 file that re-records Stage 30 is outside this stage; Backlog with that cost and the expected gain (fewer `low_quality` reports for every analyst).
- **A4 (recorded, Stages 11/12)** Relevance comes from vendor tags: off-topic and multi-ticker articles carry weight (`docs/data-limitations.md` item 10, Backlog). The analyst may cite such articles to depart from the baseline, which is the brief's design; the recorded model did point at them ("only tangentially about Apple").
- **A5 (recorded)** The percentile is against the stock's own 90 sessions only; a thin name whose articles all score 0 sits at percentile 50 with std 0 (VRSN 2024-05-01 in `real-lake-check.txt`). Backlog: a cross-sectional percentile.
- **A6 (recorded)** Social posts are off by default and none are stored, so backtests read the crowd through the news alone; short interest is a stub (`docs/data-limitations.md` items 8–9, Backlog).
- **A7 (checked, no change)** `prefetch` is computed again in `check_output` and `finalize`; `DataView` caches the reads (a repeat prefetch on the main lake 0.00 s in `real-lake-check.txt`).
- **A8 (checked, no change)** The prompt's example tag is a fixed `[E:sent:AAA:2024-02-29:level]`, as Stage 31's fixed example.
- **A9 (Backlog, Stage 35)** The checkpoint serializer's allow-list needs `SentimentReport` and `ScoreDivergence` when the analysts are wired into the graph.
- **R6 (checked, no change)** Stage 12's `max_articles` (500) caps the articles of one score; the level and `lexs` items then state the capped count. On the main lake (all 853,433 articles, every 14-day window) the most article versions tagged with an analysed stock (raw, before roundups and duplicates are dropped) was 399 (TSLA, 14 days to 2022-04-27; NVDA 377, AAPL 301); only GME (529, not a member) and SPY (which this analyst does not read as a stock) ever passed 500, so the cap does not bind ([max_articles_check.py](max_articles_check.py) → [max-articles-check.txt](max-articles-check.txt)).
- **R7 (recorded, nit)** On a non-session as-of day (the graph runs on sessions) the history's last row is labelled with that day and counted among the "sessions". Harmless; not changed.
- **R8 (recorded, model wording)** The recorded report says the baseline "rests on the 10 heaviest articles"; it rests on 104, of which the 10 heaviest are listed. The `lexs` text says both numbers; a model misreading is not a check's business. Left as recorded.

## Coverage and mutation
- Coverage ([coverage.txt](coverage.txt)): `research/sentiment.py` 100%, `tools/sentiment_tools.py` 100%, `data/sentiment/aggregate.py` 100% (before R4/R5: 99%, 98%, 100%).
- Mutation testing: see [mutation/mutation-summary.md](mutation/mutation-summary.md).

## Residual risk
Whether a divergence is warranted (the model's reading of the articles) is not testable offline beyond structure, citations and grounding; the validator only guarantees that a departure cites the stock's own articles or posts and states numbers its evidence holds. The recorded report was read in full and is sound apart from R8. A re-recording gives another answer.
