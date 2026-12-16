# Stage 40 — mutation testing of `global_macro.py`, `event_driven.py` and `light_research.py` (parts 7–11, 2026-12-15/16)

**Result: 3,155 of 3,229 mutants detected (97.7%). The 74 left are equivalent, each with its reason below; every killable mutant is detected** (the final plain round: all 17 killable survivors exit 1, all 74 equivalent ones exit 0, against the final tests). Reading the survivors found four defects, fixed test-first: A7 (a `_World` field nothing read), A8 and A9 (a documented PM input nothing read, in each pod) and **A10**: the Event-Driven pod's events horizon missed an estimated next earnings date 22–24 sessions ahead, so a drift short with unconfirmed borrow recorded the drift horizon as its hard exit instead of the session before the earliest reaction (`forced_exits` would still have closed it on time on a daily run). Everything else the survivors found was a test gap, closed by new tests.

## Setup
- mutmut 3.8.1 from `$TMPDIR/s38/mutlib` (installed `--no-deps`, as Stages 38–39), run with the worktree's venv Python. mutmut's forked workers end with SIGTRAP on this Mac and mark many mutants "suspicious", so every survivor and suspicious mutant was re-run in plain processes ([classify.sh](classify.sh), one process per mutant, `MUTANT_UNDER_TEST`, no fork; per module by [classify-by-module.sh](classify-by-module.sh): the module's test files, `test_pod_registry.py` and the edges files). The harness was validated on mutants mutmut killed (exit 1) before each round.
- **Run 1** ([run.sh](run.sh), [mutmut-setup.cfg](mutmut-setup.cfg)) on a copy of `f6af963` ([mutated-commit.txt](mutated-commit.txt), [mutated-files.sha256](mutated-files.sha256)).
- **Run 2** (`run.sh`, [run2/mutmut-setup.cfg](run2/mutmut-setup.cfg) = run 1's plus `test_light_research_edges.py`) on a copy of `a341ef8`, after A7–A9 ([run2/mutated-commit.txt](run2/mutated-commit.txt), [run2/mutated-files.sha256](run2/mutated-files.sha256)). This is the run counted.
- **Run 3** ([run-world.sh](run-world.sh), as Stage 39's `run-sector-quotas.sh`) on a copy of `4a3d3bf`, after A10 ([mutated-commit-part11.txt](mutated-commit-part11.txt), [mutated-files-part11.sha256](mutated-files-part11.sha256)): `EventDrivenPod._world` only, the one function changed after run 2 (`git diff a341ef8 4a3d3bf -- src/` is the A10 hunk alone). Its 42 mutants replace run 2's 42 `_world` mutants in the count.
- The final plain round ran on run 3's copy, whose source is the final source: run 2's copy predates A10, so the A10 test would fail there on every Event-Driven mutant and fake its kills. Each of the 85 run-2 mutants re-run there has the same `mutmut show` diff in both copies ([final/diff-check.txt](final/diff-check.txt): 85 same, 0 differ). Before each round the test files were copied into the copy and checked identical with `diff -rq`.

## History
1. **Run 1** on `f6af963` (part 7; [mutmut-run.txt](mutmut-run.txt), [results](mutmut-run.txt.results)): 3,244 mutants, **2,686 killed, 1 timeout, 341 survived, 216 suspicious**. Diffs: [survivor-diffs.txt](survivor-diffs.txt), [suspicious-diffs.txt](suspicious-diffs.txt).
2. **Triage of run 1** (parts 7–9, [triage-part7.md](triage-part7.md)): killable survivors listed with their tests; equivalent ones with a reason each. Tests in `test_event_edges.py`, `test_event_pod_edges.py`, `test_event_text_edges.py`, `test_global_macro_edges.py`, `test_global_macro_text_edges.py` and `test_light_research_edges.py`. Defects found and fixed test-first: **A7** (`_World.borrow` never read), **A8** (`EventPM`'s `closing` input never read), **A9** (`GlobalMacroPM`'s `book` input never read).
3. **Run 2** on `a341ef8` (part 9; [run2/mutmut-run.txt](run2/mutmut-run.txt), [results](run2/mutmut-run.txt.results)): 3,229 mutants (A7–A9 removed code), **2,990 killed, 6 survived, 233 suspicious, 0 timeout**.
4. **Plain re-run** of run 2's 239 (part 10; [run2/classify-recheck-&lt;module&gt;.txt](run2/)): **149 killed, 90 survive** ([run2/recheck-survivors.txt](run2/recheck-survivors.txt)).
5. **Triage of the 90** (parts 10–11, [triage-part10.md](triage-part10.md)), each diff read against the final code (run 1's reasons re-checked, not carried over by number). Four of run 1's reasons were wrong: `etf_trends` m32/m34 (a data-quality-blocked ETF has no feature column), `hedge_correlations` m21/m23 (`std() == 1` is reachable), `build_light_research_graph` m38/m41 (the path map only draws — but `mermaid()` is public output, and without it the chart loses the fan-out) and `_world` m21, which led to **A10** (fixed test-first: `span = max(pre_event_sessions, drift_horizon_sessions) + estimate_margin_sessions`). 16 killable (tests written), 69 equivalent, 5 `_world` mutants re-done in run 3.
6. **Run 3** (part 11; [run3/mutmut-run-world.txt](run3/mutmut-run-world.txt), [results](run3/mutmut-run-world.txt.results)): 42 mutants, **35 killed, 7 suspicious**; plain re-run ([run3/classify-world-event_driven.txt](run3/classify-world-event_driven.txt)): m3 killed, 6 survive. m20 (`span - 1`) is killable: the A10 test now also runs with the estimate exactly 24 sessions ahead (`[24]`). The other 5 are equivalent.
7. **Final plain round** (part 11; [final/](final/), expected outcomes [final/expected.txt](final/expected.txt)): run 2's 85 non-`_world` survivors and run 3's 6, against the final tests. **17 exit 1 (killed), 74 exit 0 (survive); all 91 as expected** ([final/classify-round-&lt;module&gt;.txt](final/)).

## Final count
| | mutants |
|---|---|
| Run 2, every function but `_world`: killed by mutmut | 2,954 |
| Run 2, every function but `_world`: killed by the plain re-run (step 4; 149 less `_world` m3) | 148 |
| Run 3, `_world`: killed by mutmut + by the plain re-run (m3) | 35 + 1 |
| Killed by the part-10/11 tests in the final round (16 of run 2, `_world` m20 of run 3) | 17 |
| **detected** | **3,155 of 3,229 (97.7%)** |
| equivalent (69 of run 2 + 5 of run 3) | 74 |

By module: `global_macro.py` 965 of 978 (13 equivalent), `event_driven.py` 1,825 of 1,874 (49), `light_research.py` 365 of 377 (12).

## The 74 equivalent mutants
Each reason was checked against the mutant's diff and the final code (full wording in [triage-part10.md](triage-part10.md)). Mutant numbers are run 2's, except `_world` (run 3).

| function | mutants | why the result cannot change |
|---|---|---|
| `_held_text`, `_trend_label`, `GlobalMacroPM.prompt_inputs` | 9; 10; 38 | `>= 0` for `> 0` inside a branch that already returned for side 0. |
| `_item_text` | 5 | `rpartition` for `partition`: the label has one space (`"<strength> <direction>"`), or is `"flat"`, which is not split. |
| `decide_macro` | 65 | `side >= 0`: reached only when `against_strong_trend` is true, which is false for side 0. |
| `hedge_correlations` | 10, 19 | `astype(None)`: pandas resolves it to float64; `and` for `or`: one flat series gives a NaN correlation, stored as `None` by `math.isfinite` either way. |
| `GlobalMacroPM.prompt_inputs`, `EventPM.prompt_inputs` | 17; 31 | `kinds` omitted: the default `MEMORY_KINDS` holds the same two kinds; recall tests membership only. |
| `etf_trends` | 18, 22, 23, 25 | all registered features, `history` 1 or 2: `vol_63d` reads the last 63 returns; more bars change no window and the last row is the same. |
| `GlobalMacroPod.draft` | 21 | `corrs = None`: `build_macro_slate` reads it only for a listed member hedge, and then it is assigned. |
| `sessions_ahead` | 1 | `<` for `<=`: `sessions(next_session(d), d)` is empty: 0 either way. |
| `upcoming_earnings` | 11, 12 | `itertuples(index=None / True)`: fields are read by name. |
| `event_book_fingerprint` | 10–12, 15–17 | `model_dump(mode=None / "XXjsonXX" / "JSON")` is python mode; both configs dump only ints, floats and strings: equal JSON. |
| `drift_exit_by`, `post_event_candidates`, `forced_exits`, `decide_events`, `_post_text`, `_live_text`, `event_problems`, `PreCandidate.exit_for` | 16, 17; 44, 45, 48, 52, 53; 7, 8, 16, 17; 119, 120, 148; 31; 6; 42; 3 | the side is ±1 there (`EventTrade` refuses weight 0; a candidate's side is ±1, car 0 skipped first), and the rules read it only through `< 0`. |
| `event_evidence` | 49, 51 | `history.get(s, None)`: `_pre_text` tests `if cars:`; `None` and `()` give the same text. |
| `EventDrivenPod.draft` | 168, 171 | `getattr(r, "low_quality", None)`: `ResearchReports` always has `low_quality`. |
| `_World.cars` | 8 | `or True`: an empty reactions read still has the `car` column: `[]` either way. |
| `_World.reaction` | 3, 6 | calendar `None`: `latest_reaction` builds the pod's own calendar from `view.config.calendar`. |
| `_World.reaction_row` | 3, 5, 6 | `n` `None` / default / 2: newest first, row 0 is the same. |
| `_World.shortable` | 5 | `None` for `False`: every read is a truth test. |
| `EventDrivenPod.__init__`, `set_event_book` | 36, 37; 3, 4 | `_previous = ""`: read only when `_previous_known` is true, which only `draft` makes so, setting `_previous` in the same statement; `_previous_known = None`: read by `not`, and only where the real value is `False`. |
| `EventDrivenPod.triggers` | 5 | `EventBook.empty(None)`: the fingerprint is read only by `require`, `to_dict` and `decide_events`, none reached from `triggers`. |
| `EventDrivenPod._world` (run 3) | 21, 24, 25, 31, 33 | `span + 2`: a date after session `span + 1` has its earliest reaction beyond `max(pre, drift)` sessions and moves no rule (each name keeps its first event); `names or True`: `view.events([], h)` reads no company events (0 rows) and `upcoming_earnings(…, set())` is `{}`; `view.events(None, h)` then the `names` filter, or `symbols` `None`/omitted after `view.events(names, h)`: the same events. |
| `_publisher` | 22, 24, 25 | `flags.get(name, None / omitted)`: `bool(None)` is `False`; `True` default: `_analyst_work` writes each report and its flag in one update, so the default is never used. |
| `build_light_subgraph` | 3, 6, 10, 41 | `input_schema` `None`/omitted: entered only by the `Send` of `symbol` and `as_of`, keys of both schemas; `add_node` without the name: `guarded` sets `run.__name__ = node`, and the publisher's function is named `publish`. |
| `LightResearchGraph.mermaid` | 2 | `xray=2`: no nested subgraph below depth 1; the charts are equal at 1, 2 and `True` (checked). |
| `LightResearchGraph.run` | 10, 20, 49, 51 | `cast(None, …)` does nothing at run time; `flags.get(symbol, None)`: a symbol with reports always has its flags (one `publish` update). |

Noted, not changed: `_world`'s horizon reads one session more than any rule needs (`span + 1` with an inclusive bound), harmless; its code comment's reason ("a date on a non-session day") does not hold for an inclusive horizon. Recorded in the Backlog.
