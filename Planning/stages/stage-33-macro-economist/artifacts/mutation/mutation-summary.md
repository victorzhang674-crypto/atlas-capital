# Stage 33 — mutation testing (parts 6–7, 2026-11-30)

**Result: 1,218 of 1,245 mutants killed (97.8%). The 27 left are equivalent (20) or equivalent in practice (7); no untested edge of Stage 33's code is left** ([final-survivors-classified.tsv](final-survivors-classified.tsv), each with its reason).

## Setup
- mutmut 3.8.1 (installed `--target $TMPDIR/s31/mutlib` in Stage 31) on a scratch copy `$TMPDIR/s33/mutcopy` of the worktree at `ee49548` ([mutated-commit.txt](mutated-commit.txt)), [mutmut-setup.cfg](mutmut-setup.cfg) as its `setup.cfg`; run with the worktree's Python, `--max-children 4`.
- Mutated: `src/atlas/agents/tools/macro_tools.py`, `src/atlas/agents/research/macro.py` (the whole files).
- Tests: `test_macro.py`, `test_macro_tools.py`, `test_macro_tools_pit.py`, `test_macro_config.py` (the live test is deselected by its marker).

## Run (part 6; [mutmut-run.txt](mutmut-run.txt), [mutmut-results.txt](mutmut-results.txt))
- 1,245 mutants in 4,273 s: 1,126 killed, 119 survived, 0 suspicious, 0 timeouts. This time no "suspicious" results, so every survivor was a real survival.
- Each survivor's diff read ([survivor-diffs.txt](survivor-diffs.txt), [survivors.txt](survivors.txt)). The gaps found, closed by new tests (part 6, no production defect; the source is unchanged since `ee49548`):
  - `data.macro` settings (z-score window, lag tolerance) were never shown to reach the transforms: `test_the_macro_settings_reach_the_transforms`, `test_growth_text_components_use_the_macro_settings`;
  - a latest value that is missing must not be replaced by an older one: `test_the_latest_value_is_never_replaced_by_an_older_one`;
  - the real rate's sign and text: `test_the_real_rate_has_its_sign_and_both_inputs`; a dashboard of exactly its two inputs: `test_a_dashboard_of_exactly_the_real_rate_inputs_has_the_real_rate`;
  - edges: value formats at 100/1000, New York dates, exactly `max_tool_items`, lookback/horizon 1, the vol window exactly full and away from the last session, fewer than three changes, the cache size 1 and `True`, a risk appetite within the slack of the cap;
  - texts the model reads: tool error messages, the no-news text, the left-out list, events today/tomorrow and an unlabelled type, a gap item per tool with its error, the stress, regime and list messages of the checks;
  - a given `tool_registry` kept; a regime error in the inputs not computed again; a failed day's consumers see the run's own frames (strengthens A3: `with_traceback(None)` had survived).
- Re-run of the 119 in plain processes with the new tests ([classify.sh](classify.sh), [classify-log-1.txt](classify-log-1.txt)): 81 killed, 38 left. Two more tests for the growth/change texts, then the 14 growth/change survivors again ([classify-log-2.txt](classify-log-2.txt)): 11 killed, 3 equivalent.

## Final count
| | mutants |
|---|---|
| total | 1,245 |
| killed by mutmut | 1,126 |
| killed by the part 6–7 tests | 92 |
| **killed** | **1,218 (97.8%)** |
| equivalent | 20 |
| equivalent in practice | 7 |
