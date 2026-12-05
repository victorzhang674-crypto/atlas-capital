# Stage 36 — mutation testing (parts 4–6, 2026-12-05)

**Result: 1,473 of 1,492 mutants of the final code detected (98.7%). The 19 left are equivalent, each with its reason in [final/equivalent.tsv](final/equivalent.tsv).** Reading the survivors found four production defects, all fixed test-first: A5 (`_fail` showed an ellipsis on a value that was not cut), A6 ("a earnings event"), A7 (a FLAT draft was told to add a drawdown stop it may not have), A8 (an event stamped exactly at the entry cutoff counted neither as known to the entry nor as after it). Every other killable survivor was a test gap, closed by tests.

## Setup
- mutmut 3.8.1 (`uv run --project <worktree> --with mutmut==3.8.1`, [run.sh](run.sh)); plain-process re-runs with [classify.sh](classify.sh) (mutmut + libcst `--no-deps` in `$TMPDIR/s36/mutlib`; one thread per library; validated in part 4: a killed mutant exits 1, a survivor 0, [classify-validate.txt](classify-validate.txt)).
- Mutated (whole files): `src/atlas/agents/thesis/{kill_criteria,registry,review,checks,prediction,context}.py` (the plan's four plus `prediction` and `context`, Rule 8). Tests: `tests/unit/agents/thesis`, `tests/unit/orchestration/test_team_director.py`, `tests/unit/cli/test_research_thesis_cmd.py` ([mutmut-setup.cfg](mutmut-setup.cfg)).

## History
1. **Part 4, first run** on `324ce32` ([mutated-commit.txt](mutated-commit.txt), [mutmut-results.txt](mutmut-results.txt)): 1,511 mutants, 1,180 killed, 20 survived, 311 suspicious (forked workers dying on this Mac, as in Stages 27–35). The 20 survivors and every suspicious diff were read ([survivor-diffs.txt](survivor-diffs.txt), [suspicious-diffs.txt](suspicious-diffs.txt)); audit A2–A3 (registry tests, `_plain` dead code) and part 5's whole-message tests and A5–A7 came out of them. A plain-process re-run of the 311 against the old tests was started ([classify-1a.txt](classify-1a.txt), [classify-1b-fast.txt](classify-1b-fast.txt), stopped at 96) and then superseded: it ran the part-4 tests on part-4 code.
2. **Part 6, final run** on `449c61c` (all part-5 tests and fixes; [final/](final/)): 1,492 mutants, 1,331 killed, 3 survived, 158 suspicious. The 158 re-run in plain processes with the full selection ([final/classify-1.txt](final/classify-1.txt)): 114 killed, 44 survived. The 47 survivors' diffs read ([final/survivor-diffs.txt](final/survivor-diffs.txt)).
3. **Part 6 tests** (commit `fdd4d06`): the killable survivors of `kill_criteria` and `registry` (16, [final/round2-list.txt](final/round2-list.txt)) re-run against them: **16 killed** ([final/classify-2.txt](final/classify-2.txt)). 14 of the 31 others are equivalent; the 17 of `context.py` belong to code changed by A8, so `context.py` was mutated again.
4. **Part 6, `context.py` on `fdd4d06`** ([final/context-mutmut-results.txt](final/context-mutmut-results.txt), [final/mutmut-setup-context.cfg](final/mutmut-setup-context.cfg)): 182 mutants, 149 killed, 33 suspicious; plain processes: 28 killed, 5 survived ([final/context-classify-1.txt](final/context-classify-1.txt), [final/context-survivor-diffs.txt](final/context-survivor-diffs.txt)), all equivalent. `git diff 449c61c fdd4d06 -- src config` touches only `context.py`, so the other five files' mutants are those of the final code.

## Tests added in part 6 (all pass on the final code)
- `test_kill_criteria_parse.py`: `test_each_refusal_gives_its_whole_message` (+4 cases: drawdown and event-type argument counts, a drawdown that is not a number, a criterion over 200 characters), `test_a_criterion_of_exactly_the_length_limit_is_parsed`.
- `test_thesis_registry.py`: `test_a_publish_without_a_note_stores_an_empty_note`, `test_a_positive_entry_price_below_one_is_accepted`, `test_a_same_day_republish_returns_that_day_s_latest_row`, `test_a_thesis_id_used_by_another_ticker_is_refused_by_name`, `test_a_change_keeps_the_publishing_run_id`, `test_a_bad_transition_target_is_refused_with_the_whole_message`.
- `test_thesis_context_edges.py` (new; a stand-in view returning the frames `DataView` returns): the event at the exact entry cutoff (A8, red first) and one microsecond before it, the configured decision time, date-only events on and after the entry day, timed and date-only events mixed, `kill_context(...).events_since` with `event_occurred` hit / clear, the next earnings skipping other event types and on the view's own day, the entry basis taken from the last session before the entry, and the `DataError` naming the window.

## Final count (the final code)
| | `kill_criteria`, `registry`, `review`, `checks`, `prediction` | `context` | total |
|---|---|---|---|
| mutants | 1,310 | 182 | 1,492 |
| killed by mutmut | 1,251 | 149 | 1,400 |
| killed in plain processes (suspicious) | 29 | 28 | 57 |
| killed by the part-6 tests | 16 | – | 16 |
| **detected** | **1,296 (98.9%)** | **177 (97.3%)** | **1,473 (98.7%)** |
| equivalent | 14 | 5 | 19 |

The 19, by kind: SQL and pandas spelling (6), branches made unreachable by an earlier one (3), values clipped, falsy alike or restored by a later conversion (3), boundaries with the same result or no ties (3), and read caps or wider reads that a later filter makes equal (4 in `context`, one of them the 64-event cap, which changes a result only for a thesis that sees more than 64 company events).
