# Stage 35 — mutation testing (parts 4–5, 2026-12-03)

**Result: 1,318 of 1,343 mutants of the final code detected (98.1%): 1,317 killed and 1 timeout (an endless loop that every evidence test hits). The 25 left are equivalent, each with its reason in [final-survivors-classified.tsv](final-survivors-classified.tsv); no untested edge of Stage 35's code is left.** Reading the survivors found no production defect: every killable one was a test gap (mostly wiring: settings and services handed on, log fields, the debate side of `research_team`), closed by new tests (below).

## Setup
- mutmut 3.8.1 (`uv run --project <worktree> --with mutmut==3.8.1`; offline copy for plain-process re-runs in `$TMPDIR/s34/mutlib`), [mutmut-setup.cfg](mutmut-setup.cfg) as the copy's `setup.cfg`, the worktree's Python, `--max-children 4`.
- Mutated (whole files): `src/atlas/agents/debate/*.py` (`bull`, `bear`, `red_team`, `debater`, `evidence`, `protocol`, `render`, `scoring`, `store`, `turns`) and `src/atlas/orchestration/team.py`.
- Tests: `tests/unit/agents/debate`, `tests/unit/orchestration/test_team.py`, `test_orchestration_debate.py`, `test_graph_recorded.py`.
- The copy is of `bfd38f5` ([mutated-commit.txt](mutated-commit.txt)). No file under `src/` or `config/` changed after it (`git diff --quiet bfd38f5 -- src config`, part 5), so the mutants are those of the final code; only tests were added.

## Run (part 4; [mutmut-run.txt](mutmut-run.txt), [mutmut-results.txt](mutmut-results.txt))
- 1,343 mutants in 811 s: 1,139 killed, 14 survived, 1 timeout, 189 suspicious ([survivors.txt](survivors.txt), [suspicious.txt](suspicious.txt)).

## Part 5: classification
1. **Script check.** [classify.sh](classify.sh) runs each mutant's tests in a plain process (no fork; mutmut's forked workers die on this Mac in tests that run real agents and chromadb memory, as in Stages 27 and 34). On a mutant mutmut killed (`store.x_debate_row__mutmut_1`) it fails (exit 1), on a survivor (`store.x_debate_row__mutmut_18`) it passes (exit 0): [classify-validate.txt](classify-validate.txt).
2. **The 189 suspicious, old tests** ([classify-1.txt](classify-1.txt)): 68 killed, **121 survived**, none errored. So "suspicious" here was mostly real survivors, not only fork deaths: they sit in code that runs the full debate (wiring and logs), which mutmut's workers could not finish.
3. **The timeout** `evidence.x__part__mutmut_8` (`while part not in taken`): every evidence build then loops forever; both halves of `test_debate_evidence.py` hit the 120 s limit in a plain process ([timeout-mutant.txt](timeout-mutant.txt)). Detected.
4. **Every survivor's diff read** (the 14 + the 121; [survivor-diffs.txt](survivor-diffs.txt)). Tests added for every killable one (below), copied into the copy, and the 135 re-run ([round2-list.txt](round2-list.txt), [classify-2.txt](classify-2.txt)): **109 killed, 26 left**. One of the 26 was still killable (`research_team` with no `config`, the default path, never run): one more assertion, re-run: killed ([classify-3.txt](classify-3.txt)). **25 left, all equivalent.**

## Tests added (part 5; all pass on the final code, each kills its mutants)
- `test_debate_store.py::test_a_debate_with_no_red_team_target_round_trips` — a level debate (`red_team_target` None) stored and read back (row and DuckDB); the database gives back a plain `datetime`.
- `test_debate_scoring.py::test_converged_ranks_each_sides_key_points_with_the_discount` — each side's own top `k`, uncited claims discounted below cited ones; `::test_every_scored_claim_in_full` — whole `ScoredClaim`s incl. the red team's (never conceded) and a same-round concession acting on nothing (D12); the two error messages matched in full.
- `test_debate_protocol.py::test_early_stop_weighs_the_key_points_as_configured` (with the `debate.done` log of an early stop), `::test_a_red_team_attack_on_the_side_behind_is_ignored_in_the_score` (audit A3 end to end: a red-team contest of the side behind survives its repair turn and is ignored by the final score), `::test_the_protocol_hands_its_services_to_every_debater_and_logs_the_result` (config, prompts, audit log and clock reach all three debaters; the `debate.done` log line), `::test_a_turn_over_the_claim_limit_keeps_its_strongest_claims`.
- `test_debaters.py::test_each_debater_recalls_memory_k_of_its_own_lessons_on_the_symbol` (×3: agent, query, `memory_k`, symbol, lessons only), `::test_questions_are_optional`, `::test_an_opening_that_concedes_is_told_it_sees_no_other_turn`.
- `test_debate_evidence.py::test_every_extra_field_after_a_missing_one_or_a_model_is_shown` — an unset extra field skipped, not the end; a model field then later fields; a list of plain values; two sources.
- `test_team.py::test_research_team_hands_its_services_to_every_analyst`, `::test_research_team_wires_the_debate` (no macro → no outlook; the store, traces and memory reach the debate); the default-config team; extended: the regime-unavailable log's `day` and the macro path's `macro_economist` label, the traceback's origin frame on a re-raised cached failure, the `failed` field of the day-input log, `DayInputs.from_lake(size=)` and the cache names.

## Final count (the final code)
| | mutants |
|---|---|
| total | 1,343 |
| killed by mutmut | 1,139 |
| killed in plain processes (suspicious, old tests) | 68 |
| killed by the part-5 tests | 110 |
| timeout (endless loop, detected) | 1 |
| **detected** | **1,318 (98.1%)** |
| equivalent | 25 |

The 25, by kind ([final-survivors-classified.tsv](final-survivors-classified.tsv)):
- **`zip(strict=...)` (9):** `entry_labels` makes one label per claim, so the two sequences always have the same length.
- **SQL and pandas spelling (4):** keyword and column case, `XXXX` read by DuckDB as a table alias, pandas lower-casing `orient`.
- **`typing.cast` strings (4):** no effect at run time.
- **Boundaries made unreachable (2):** `winning_side`'s `>`/`>=` after the equality case was handled.
- **Values always overwritten or equal (6):** `rounds` before a loop that always runs (`max_rounds` ≥ 1), the stored `run_id` taken from another run of the same run context, an equal copy of a claim, `popitem(last=None)` = `last=False`.
