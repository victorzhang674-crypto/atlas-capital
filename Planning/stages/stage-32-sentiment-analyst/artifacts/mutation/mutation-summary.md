# Stage 32 — mutation testing (part 4, in progress)

## Setup
- mutmut 3.8.1 as a throwaway tool on a scratch copy of the worktree (`$TMPDIR/s32/mutcopy`, made after the re-audit fixes R1–R5), [mutmut-setup.cfg](mutmut-setup.cfg) as its `setup.cfg`; run with the worktree's Python and `PYTHONPATH=<copy>/mutants/src:$TMPDIR/s31/mutlib` (mutmut and its dependencies installed `--target` there in Stage 31).
- Mutated: `src/atlas/agents/tools/sentiment_tools.py`, `src/atlas/agents/research/sentiment.py`, `src/atlas/data/sentiment/aggregate.py` (the whole file; Stage 32 changed `decayed_sentiment`, `_chosen`, `_aggregate`, `detail`).
- Tests: `test_sentiment.py`, `test_sentiment_tools.py`, `test_sentiment_tools_pit.py`, `test_sentiment_config.py`, `tests/unit/data/sentiment` (231 tests, the live test deselected).

## Run 1 (2026-11-29, [mutmut-run.txt](mutmut-run.txt), [mutmut-results.txt](mutmut-results.txt))
- 1,456 mutants: 1,322 killed, 2 survived, 132 "suspicious" (mutmut's forked workers end with SIGTRAP on this Mac when the tests pass).
- The 134 not killed ([survivors.txt](survivors.txt)) re-run in plain processes ([classify.sh](classify.sh) → [classify-log-1.txt](classify-log-1.txt); the copy's `test_sentiment_detail.py` was first updated with the edit test added after the copy): **9 killed, 125 survived** ([survivors-after-classify.txt](survivors-after-classify.txt)). Harness checked: the selection collects 231 tests in the worktree too, and a survivor is active in the copy (`x__count__mutmut_1`: `_count(1, "article")` returns "1 articles" with every test green).
- Survivors by function (to be read one by one, in the next chat): `sentiment_tools` — `_count` 2, `_history` 6, `baseline` 9, `percentile_bounds` 2, `fmt_percentile` 1, `_reading` 3, `reading` 1, `_level` 3, `_trend` 4, `_compound` 1, `_price` 3, `_price_span` 1, `_articles` 4, `sentiment_series` 1, `social_posts` 5, `prefetch` 5; `research/sentiment` — `_band` 2, `anchoring_problems` 1, `_divergence_texts` 2, `symbol` 1, `check_output` 7, `finalize` 4; `aggregate` — `decay_weights` 3, `decayed_sentiment` 4, `Sentiment.__init__` 1, `_as_of` 6, `_scored` 11, `_chosen` 9, `detail` 9, `daily` 14 (`aggregate`'s Stage 12 functions are exercised mainly by Stage 12's own tests, which are in the selection; many of these may be equivalent).

## Not done yet
Reading each survivor's diff, classifying it (equivalent / real gap), killing the real ones test-first, the second run and the final count.
