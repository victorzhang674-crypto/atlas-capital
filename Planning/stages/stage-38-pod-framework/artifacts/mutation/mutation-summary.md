# Stage 38 — mutation testing of `src/atlas/agents/pods/` (parts 5–6, 2026-12-13)

**Result: 1,543 of 1,566 mutants detected (98.5%). The 23 left are equivalent, each with its reason below; every killable mutant is detected.** Reading the survivors found no production defect. It found test gaps, closed by new tests only (`src/` is unchanged since the mutated commit). Two survivors first judged equivalent in part 5 turned out to be killable and are now killed: the pod's `_age` on the calendar's last day (`_age` m1) and the factory's configured calendar (`fundamental_ls_factory` m19).

## Setup
- mutmut 3.8.1, run from `$TMPDIR/s38/mutlib` (installed `--no-deps`) with the worktree's venv Python, on a copy of commit `fb143d6` ([mutated-commit.txt](mutated-commit.txt), [mutated-files.sha256](mutated-files.sha256)), with [mutmut-setup.cfg](mutmut-setup.cfg) as `setup.cfg` ([run.sh](run.sh)). Mutated: every module of `src/atlas/agents/pods/` (`base.py`, `mandate.py`, `registry.py`, `fundamental_ls.py`, `__init__.py`). Tests: `tests/unit/agents/pods`.
- Plain-process re-runs with [classify.sh](classify.sh): one process per mutant, `MUTANT_UNDER_TEST`, no fork (mutmut's forked workers end with SIGTRAP on this Mac and show as "suspicious"). Validated first ([classify-validate.txt](classify-validate.txt)): a mutant mutmut killed exits 1, a survivor exits 0. Exit 1 = killed, 0 = survived.
- `git diff fb143d6 -- src config docs` is empty at every re-run: the mutants are those of the final code; only tests changed. Before each round the pod tests were copied into the mutant copy and checked identical with `diff -rq`.

## History
1. **mutmut run** on `fb143d6` ([mutmut-run.txt](mutmut-run.txt), [results](mutmut-run.txt.results)): 1,566 mutants, **1,386 killed, 0 timeout, 113 survived, 67 suspicious**. Diffs of the 180: [survivor-diffs.txt](survivor-diffs.txt).
   - Incident: a duplicate chat ran `rm -rf` + rsync on the same mutant copy before the run and then stopped for good. The copy was rebuilt with `tar`, checked identical to the worktree (`diff -rq`, sha256 list) and re-checked after the run. The run is valid (worklog, chat 5).
   - A first plain-process round over all 180 was too slow and was stopped after 24 lines ([classify-1-partial.txt](classify-1-partial.txt)); not counted.
2. **Round 1** ([rounds.sh](rounds.sh)): the 67 suspicious mutants against the tests mutmut ran → [classify-1.txt](classify-1.txt): **9 killed, 58 survive** ([round3-list.txt](round3-list.txt)).
3. **Round 2**: tests written for the 113 survivors (part 5), then the 113 run against them ([round2-list.txt](round2-list.txt)) → [classify-2.txt](classify-2.txt): **93 killed, 20 survive**.
4. **Round 3** (part 6): the 58 of round 1 against the part-5 tests → [classify-3.txt](classify-3.txt): **2 killed** (`FundamentalPM.prepare` m34, m38: the run id), **56 survive**.
5. Each survivor's diff re-read against the code. 51 of the 56 were killable (exact evidence texts and sources, the `short` side, unknown sectors, slots when holds fill the names, the threshold tolerance, the exact rationale limit, the memory recall's `k`, `outlook_of`'s message), and so were 2 of round 2's 20 (below). Tests written for all 53.
6. **Round 4**: the 56 and the 2 against the new tests ([round4-list.txt](round4-list.txt)) → [classify-4.txt](classify-4.txt): **53 killed, 5 survive**, exactly the 5 judged equivalent.

## Final count
| | mutants |
|---|---|
| killed by mutmut | 1,386 |
| timeout (detected) | 0 |
| killed in plain processes, round 1 (suspicious, old tests) | 9 |
| killed by the new tests, rounds 2–4 | 93 + 2 + 53 = 148 |
| **detected** | **1,543 (98.5%)** |
| equivalent | 23 |

## The 23 equivalent mutants
Each reason was checked against the mutant's diff and the code it changes.

| function | mutants | why the result cannot change |
|---|---|---|
| `mandate._side_allowed` | 4, 7, 8 | `side >= 0` / `side <= 0` / `side < 1` for `side > 0` / `side < 0`: only side 0 differs, and side 0 is allowed by the final `or side == 0` either way (sides are the ints -1, 0, +1). |
| `mandate._side_name` | 5 | `side >= 0` for `side > 0`: the name is asked only for a side that is not allowed, and side 0 is always allowed, so side 0 is never named. |
| `apply_mandate` | 99 | `excess >= 0` for `excess > 0`: with `excess == 0` the body runs, but `order[:0]` drops nothing; the sorts have no other effect. |
| `_desc` | 3 | terminator 1 for 0: both sort above every `-ord(c)` value (≤ −1 for any ticker character), so every order of two tickers is the same. |
| `PodBook.empty` | 6 | `cls(pod, as_of)` for `cls(pod, as_of, {})`: the default is an empty `FrozenDict`, and `__post_init__` normalises both to the same empty book. |
| `Pod.propose_report` | 53, 54, 55 | `model_dump(mode=None / "XXjsonXX" / "JSON")`: pydantic treats any mode but `"json"` as python mode; `AuditLog.record` normalises the payload with `json.loads(canonical_json(payload))`, whose encoder writes the python values (dates as ISO strings, tuples as arrays, the thawed weight map) as the same JSON. |
| `select_opens` | 17, 22, 23 | `side >= 0` / `side <= 0` / `side < 1`: a candidate's side is its thesis direction's sign, and FLAT theses never become candidates, so sides are ±1. |
| `select_opens` | 26, 29 | `zip(..., strict=None)` / `strict` omitted for `strict=False`: `None` is false and the default is `False`; the lists may differ in length either way. |
| `select_opens` | 59, 62 | the single-name rank 2 for 1: only the order against rank 0 matters (pairs and hedges), and in the no-pair branch every unit has the same rank. |
| `select_opens` | 64 | `sort(key=None)` for the key `(rank, -confidence, ticker)`: the tuples are compared on the same first three elements, and these are unique (one thesis per ticker; a paired name never appears as a single), so the fourth (the candidates) is never compared. |
| `fundamental_ls._side_allowed` | 3 | `sign >= 0` for `sign > 0`: only sign 0 differs; it is called with a candidate thesis' sign (FLAT is screened out before) and with a held name's side (book weights are non-zero), never 0. |
| `build_slate` | 58 | `side >= 0` for `side > 0` in the "held long/short" text: a held name's side is never 0. |
| `pm_evidence` | 21 | `weight >= 0` for `weight > 0`: `PodBook` refuses a zero weight. |
| `FundamentalPM.prompt_inputs` | 49 | `h.side >= 0` for `h.side > 0`: `Hold.side` is ±1 by construction. |
| `FundamentalPM.prompt_inputs` | 20 | `kinds` omitted: the default `MEMORY_KINDS` is `("episode", "lesson")`, the same two kinds as `RECALLED`, and `AgentMemory.recall` uses `kinds` as a set (`"episode" in kinds`, `"lesson" in kinds`). |

## Tests added from the survivors (all pass on the final code)
- Part 5 (round 2; listed in the worklog, chat 5): `test_pod_base.py`, `test_pod_mandate.py`, `test_fls_rules.py`, `test_fundamental_pm.py`, `test_fundamental_pod.py`, `test_pod_registry.py` (24 tests: 189 → 213).
- Part 6 (round 4; 13 tests: 213 → 226):
  - `test_fundamental_pm.py`: `test_every_evidence_item_has_its_id_source_text_and_stamp`, `test_a_low_quality_outlook_is_one_item_that_says_so`, `test_a_thesis_line_joins_its_catalysts_and_kill_criteria`, `test_prepare_keeps_the_run_and_stamps_the_evidence_just_before_the_cutoff`, `test_the_prompt_inputs_name_sides_sectors_flips_and_slots`, `test_the_pm_recalls_memory_k_lessons_and_episodes`, `test_a_rationale_exactly_at_the_limit_is_no_problem`.
  - `test_fls_rules.py`: `test_a_long_held_under_a_short_only_mandate_is_a_forced_exit`, `test_a_conviction_within_the_tolerance_of_the_threshold_opens`, `test_a_name_not_held_is_a_candidate_that_is_no_flip`.
  - `test_fundamental_pod.py`: `test_the_factory_s_pod_counts_ages_on_the_configured_calendar` (factory m19), `test_a_thesis_written_on_the_calendar_s_last_day_is_zero_sessions_old` (`_age` m1).
  - `test_pod_base.py`: `test_outlook_of_names_the_type_it_refuses`.
