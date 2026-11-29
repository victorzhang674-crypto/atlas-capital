# Stage 31 — re-audit report (2026-11-28)

Second, independent audit of the whole stage, asked by the owner after the stage was `DONE` and merged ("can you re-audit the work for the entire stage?"). Done inline (no subagent), from a fresh read of the code rather than the first audit's conclusions. Raw output of the re-run: this folder (`verify-brief.txt`, `pytest-full.txt`, `make-check.txt`, `test-integration.txt`, `coverage.txt`); the first verification's files in `../` are left as they were.

## What was read
- Every line of the stage's source diff `068775f..38c8203` (13 files: `news_tools.py`, `research/news.py`, the prompt, the contract, the config, the Stage 26 framework edits in `base.py` / `evidence.py` / `checks.py`, docs).
- The brief, `plan.md` D1–D9, the first audit (`../audit-report.md`), the guard, replay and live tests, the recorded fixture (`expected_report.json`, the prompt in `llm_cache.jsonl`), the Backlog and Decisions rows in `PROGRESS.md`.
- The Stage 11/12 code the tools rely on: `DataView.news` / `events`, `Events.upcoming` (the window starts at the as-of day), `estimated_earnings` (last report + 52 weeks).

## Acceptance criteria, re-checked
| Criterion | Evidence (re-run in this chat) |
|---|---|
| Every catalyst has an evidence ID | `NewsCatalyst.evidence_id: NonEmptyStr` (schema); framework citation of a string `evidence_id` (unknown → repair → `low_quality`); `test_every_catalyst_has_an_evidence_id_the_run_showed`; the replay test asserts each recorded catalyst's id was shown and cited |
| The empty-news path is tested | `test_with_no_news_*` (4 now, R1 added one), `test_the_cap_holds_even_when_the_repair_fails` (0.2 < the 0.3 low-quality cap), `test_a_missing_news_table_is_the_empty_path_with_a_citable_gap` |
| Offline replay works | `test_the_recorded_aapl_run_replays_offline` (no key, no lake, cache hit, cost 0, report equal to the recorded one): passed in the re-run |
| Recorded as Stage 29's fixtures | `tests/fixtures/recorded/stage-31-news-aapl-2024-05-01/` (lake slice, exported cache, report, run, README) |
| Brief Verify | `uv run pytest tests/unit/agents/research/test_news.py -q` → see the results below |

## Confirmed sound
- **Point in time:** the tools read only through `DataView`; computed items are timed at cutoff − 1 µs; the events window is `[as-of day, +horizon]`, so no "−N days ahead" text can occur; no `datetime.now`, no network, no `print` in the new modules.
- **Reach of the framework change:** no other model in `src/` has a string `evidence_id` field, so D2 changes no other agent's citation check; `finalize` is identity by default and runs inside the `try`, so a failing `finalize` is traced `failed`.
- **Fixture:** the recorded report is coherent with its evidence (the estimated 2024-05-02 earnings is said to be an estimate; "7 of 8 positive" and "2.1%" are the `rxs` summary's own numbers).
- **Records:** first-audit items A6, A7 and A9 are in the Backlog; CI on the last records commit `b176c33` finished `success` on both runs (46182021728 `main`, 46182021466 branch).

## New findings
- **R1 (defect, fixed test-first)** The empty-news guard accepted the "no news" statement *anywhere* in the summary, while the prompt and the repair text ask for it in "Material vs noise:". A report with no company articles could say "The flow is quiet and routine" there and pass by writing "There is no news of an ex-dividend date" under "Event calendar:". Now only the "Material vs noise:" section counts (`checks.section_text`, new, unit-tested). Tests: `test_with_no_news_saying_so_in_another_section_is_not_enough` (red, then green), `test_section_text_is_the_text_up_to_the_next_section`.
- **R2 (defect, fixed test-first)** Two dates in tool texts were **UTC** calendar dates: the coverage item's "newest published" and a scheduled event's "latest published". An article from 20:00 New York on the eve of the as-of day read "newest published <as-of day>", so a stale evening story looked like same-day news. Both now use `market_date` (New York), like the reaction items already did. Tests: `test_newest_published_is_the_new_york_date`, `test_latest_published_of_an_event_is_the_new_york_date` (both red, then green). The recorded fixture is unchanged: AAPL's newest article there is 11:14Z = 07:14 New York the same day, so the prompt text, and so the cache key, are identical (the replay test passes).
- **R3 (recorded, not changed)** `agents.news.lookback_days` accepts 1–90 while the brief describes a 14–30-day analyst. The default is 21. The wider bounds let tests use hand-computed windows (1, 2 and 60 days). A bound of [14, 30] would only matter for someone editing `fund.yaml`, so I left it unchanged; tightening it is the owner's call.
- **R4 (nit, recorded)** With `lookback_days: 1` the coverage text reads "1 calendar days" (only reachable in tests).
- **R5 (recorded, by design)** With no company article, a catalyst may still cite a sector peer's `news:` item. A peer's story can be a real sector catalyst, and the guard is about the company's own news, so this is allowed.
- **R6 (recorded)** The estimated-date text says "last report date plus 52 weeks", restating Stage 12's `timedelta(weeks=52)` in words. If Stage 12 changes its rule, this text goes stale; a test pins the text, not the coupling.
- **R7 (recorded, by design)** The `-m llm` live test accepts `low_quality` as well as `ok`: a real model's answer varies, and the recorded `ok` run is what the replay pins.

## Not re-done
- Mutation testing was not re-run over the whole stage (first run: 707 of 717 killed, the 10 left equivalent). The re-audit's code changes are three lines of `news_tools.py`, one of `news.py` and the new `section_text`, each covered by a test that failed before the change; the coverage run is below.
- No new live LLM call: the recorded prompt is unchanged (R2), so the recording stays valid.

## Results of the re-run
On the re-audit tree (`b176c33` + the R1/R2 changes, uncommitted at run time), script `verify.sh` in this folder:

| Command | Result |
|---|---|
| `uv run pytest tests/unit/agents/research/test_news.py -q` (brief Verify) | 61 passed, exit 0 |
| `uv run pytest -q` | 5934 passed, 84 deselected, exit 0 |
| `make check` | exit 0: ruff all checks passed, 544 files already formatted, mypy no issues in 194 files, 5931 + 3 timing passed |
| `make test-integration` | 48 passed, 15 skipped, exit 0 |
| coverage (stage tests) | `news_tools.py` 100%, `research/news.py` 100%, `checks.py` 98% (lines 89–90, an `InvalidOperation` branch from commit `440d40ab`, an earlier stage, not hit by these test folders; `section_text` fully covered) |

## Verdict
The stage's acceptance criteria hold, with fresh evidence. Two real but small defects (R1, R2) were found and fixed test-first; R3–R7 are recorded. Stage 31 stays `DONE`.
