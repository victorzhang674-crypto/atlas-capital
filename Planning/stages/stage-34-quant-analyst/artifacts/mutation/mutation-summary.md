# Stage 34 — mutation testing (parts 6–7, 2026-12-02)

**Result: 1,936 of 1,996 mutants of the final code killed (97.0%). The 60 left are equivalent (50) or equivalent in practice (10); no untested edge of Stage 34's code is left** ([final-survivors-classified.tsv](final-survivors-classified.tsv), each with its reason). Reading the part-6 survivors found one production defect, **A15** (zero momentum volatility gave `ratio inf`, a false spike), fixed test-first.

## Setup
- mutmut 3.8.1 (`uv run --project <worktree> --with mutmut==3.8.1`; offline copy for plain-process re-runs in `$TMPDIR/s34/mutlib`), [mutmut-setup.cfg](mutmut-setup.cfg) as the copy's `setup.cfg`, the worktree's Python, `--max-children 4`.
- Mutated (whole files): `src/atlas/agents/research/quant.py`, `src/atlas/agents/tools/quant_tools.py`, `src/atlas/quant/agent_inputs.py`.
- Tests: `test_quant.py`, `test_quant_tools.py`, `test_quant_tools_pit.py`, `test_quant_inputs.py`, `test_quant_config.py` (the live test is deselected by its `llm` marker).

## Run 1 (part 6, copy of `93a8852`; [mutated-commit.txt](mutated-commit.txt), [mutmut-run.txt](mutmut-run.txt), [mutmut-results.txt](mutmut-results.txt))
- 1,993 mutants in 1,342 s: 1,820 killed, 173 survived, 0 suspicious, 0 timeouts. Every survivor's diff read ([survivors.txt](survivors.txt), [survivor-diffs.txt](survivor-diffs.txt)); the plan for each group is in [hand-off 3](../../handoffs/handoff-3.md).
- Found: **A15** in `crowding_reading` (audit report): fixed test-first in part 7.

## Tests added (part 7; worklog 14:50 and 15:40)
- Validator edges: signs at position 0 and 2, a text ending in a dash, a sign right after a tag or a date (two mutants hand-off 3 had called equivalent: the replacement text "XX XX" reads as a letter, so they were killable), two unstated numbers of a sentence, two listed sentences, exactly five sentences, the fallback's tagging (a space before a period, a closing X).
- Texts the model reads: full error messages (`symbol`, `quant_inputs`, the no-scored-member reason), "(not supplied)" for pieces with no reason, the caller's reasons, two wrong signal names, two missing sections.
- Numbers: rounding as shown (multi-factor view 0.0123/0.46, PEAD 0.0582, percentile 4.3, combined 0.0477), a ratio of exactly 1.50 (bisection), the top group at exactly the quantile, a score of exactly -0.10, coverage exactly at the minimum, exactly 252 sessions, all-NaN momentum, a -1.0 clip, the sample standard deviation (ddof 1) of the crowding vols.
- Inputs: nested folder and repeated save, stable `meta.json`, adjustments round trip, a model whose own config differs from the view's (through build and load), IC weights read at the view's day (the main lake's AAPL run is IC-weighted), a view with another risk-model hash, the factor cache handed to the build (pass-through spy; hand-off 3 had called these equivalent in this world).

## Run 2 (part 7, copy of `fee0181`, the code after A15 and the tests above; [mutated-commit-2.txt](mutated-commit-2.txt), [mutmut-run-2.txt](mutmut-run-2.txt), [mutmut-results-2.txt](mutmut-results-2.txt))
- Run again from scratch rather than re-running the 173 old survivors on `93a8852`: that copy predates A15, so the A15 test would have had to be deselected and `crowding_reading`'s new code would have gone unmutated.
- 1,996 mutants in 1,316 s: **1,932 killed, 64 survived**, 0 suspicious, 0 timeouts ([survivors-2.txt](survivors-2.txt), [survivor-diffs-2.txt](survivor-diffs-2.txt), every diff read).
- Three more tests for what was still killable (`quant_inputs`' message, the ddof convention, IC weights), then the 64 re-run in plain processes ([classify.sh](classify.sh) with `COPY=$TMPDIR/s34/mut2`, the three changed test files copied into the copy, its source unchanged): **4 killed, 60 left** ([classify-log-2.txt](classify-log-2.txt)). Sanity check of the script: two mutants mutmut had killed fail there too.

## Final count (the final code, run 2)
| | mutants |
|---|---|
| total | 1,996 |
| killed by mutmut | 1,932 |
| killed by the last three tests | 4 |
| **killed** | **1,936 (97.0%)** |
| equivalent | 50 |
| equivalent in practice | 10 |

The 60, by kind ([final-survivors-classified.tsv](final-survivors-classified.tsv)):
- **Recomputed instead of passed (15):** `prefetch` and `quant_summary` re-read a deterministic reading instead of using the one handed in: same value.
- **dtype / reindex no-ops (20):** the frames are float64 already and the risk model's frames are aligned in model order.
- **Calendar (6):** a calendar built with `config=None`. Three are equivalent, because `latest_reaction` then builds the view's own calendar. Three are equivalent in practice: the default calendar's sessions are the same inside its 2000–2030 range.
- **Boundaries at a tolerance (4):** a comparison against `x ± 1e-9`/`1e-12` flipped between `<` and `<=`. These differ only at exactly that float.
- **Invariants (8):** the coverage index equals the components index; an empty multi-factor frame goes with its `missing` reason; all-zero weights never reach the build; `weights(view, None)` resolves to the same config.
- **Others (7):** a date's year cut to 5 characters, `"XXXX"` as "no sign", `/ ±1`, `-0.0`, confidence `>=` the cap, `behind` unused, and exact float ties in contributions.
