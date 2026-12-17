# Stage 41 — mutation testing of `views.py` and `black_litterman.py` (part 3b, 2026-12-17)

**Result: 1,275 of 1,336 mutants detected (95.4%). The 61 left are equivalent, each with its reason below; every killable mutant is detected** (final plain round: all 61 exit 0, i.e. survive, as expected; the harness was checked on four mutants the final run killed: all exit 1).

## Setup
- mutmut 3.8.1 (`$TMPDIR/s41/mutlib`, `--no-deps`; `libcst`, `junit_xml` and `setproctitle` copied from Stage 38's lib), run with the worktree's venv Python on a scratch copy made with `git archive HEAD` ([run.sh](run.sh), [mutmut-setup.cfg](mutmut-setup.cfg): the two modules, tests `test_black_litterman.py` and `test_views.py`). The mutated source hashes are in [mutated-files.sha256](mutated-files.sha256), the commit in [mutated-commit.txt](mutated-commit.txt).
- mutmut's forked workers did not SIGTRAP this time (0 suspicious in every run), but every survivor was still re-run in a plain process against the copy's own tests ([classify.sh](classify.sh), `MUTANT_UNDER_TEST`) as in Stage 40: exit 1 = killed, 0 = survives. In every round all survivors exited 0 in the plain run too.

## History
1. **Run 1** on `b266158` ([run1/](run1/)): 1,345 mutants, **1,143 killed, 202 survived**. All 202 survived the plain re-run too ([run1/classify-round1.txt](run1/classify-round1.txt)); diffs in [run1/survivor-diffs.txt](run1/survivor-diffs.txt). Reading them found these untested things, now pinned by tests (`test_black_litterman.py` and `test_views.py`, section "Task 9"): the error messages that name the offending argument (`sigma`, `w_mkt`, `p`, `q`, `omega`, `confidence`, `delta`), the boundaries `sessions_per_year` = 1, `short_horizon_days` = 1, a confidence exactly at the cap (not capped), a model exactly at the age limit, a sector with exactly two names, a cap below 1; `risk_free` entering a `total` view's Q; the pseudo-inverse scale (a posterior that does not depend on the scale of P and Q); the numpy overflow and invalid warnings in `idzorek_omega` (they must stay an error `ValueError`); the `gain` shape with no views; an ETF listed before the stocks in `sectors_of`; the defaults `config=None` / `calendar=None` and that a given calendar is used; `premium`, `no_cap` and the result's frame labels (`sigma_bl`, `cov_mean`, `pick`, `gain`, `tilt`) and fields (`BLView.basis`, `q_raw`, `confidence_raw`); the per-pod counts; `clipped_names`; the fields of the summary log line and the prior-only warning.
   - **One code change from the survivors:** in `expected_returns`, `sigma = pd.DataFrame(sigma_arr, index=..., columns=...)` was dead code (read only for an empty universe, where the earlier assignment is used). It is removed (`empty` for the empty universe), which also removed seven equivalent mutants.
2. **Run 2** on `6fe2515` ([run2/](run2/)): 1,336 mutants, **1,262 killed, 74 survived**. Reading them found five more gaps: the exact message of the missing-caps error, of the missing-momentum error, `values >= scale` in the pseudo-inverse (an all-zero pick row), the pseudo-inverse cut-off itself (`* 2`, `- ` and `/ 3` on the scale: killed by a parametrised test that places an eigenvalue ratio just on each side of 1e-12; the cases were found by measurement, see the test's comment), a model with no sector factors (`DataError`, not `AttributeError`), and a calendar taken from the config. Tests added.
3. **Run 3 (final)** on `be6ae94` (this directory): 1,336 mutants, **1,275 killed, 61 survived**; the 61 are classified below. [classify-final.txt](classify-final.txt): all 61 exit 0 (survive); [classify-harness-check.txt](classify-harness-check.txt): four mutants killed by run 3 all exit 1 in the plain harness, so the harness detects kills.

## Final count
| | mutants |
|---|---|
| `views.py` | 210 mutants: 209 detected, 1 equivalent |
| `black_litterman.py` | 1,126 mutants: 1,066 detected, 60 equivalent |
| **detected** | **1,275 of 1,336 (95.4%)** |
| equivalent | 61 |
| killable and not killed | 0 |

(1,336 = 210 + 1,126; mutmut counts are in [mutmut-run.txt](mutmut-run.txt), results in [mutmut-run.txt.results](mutmut-run.txt.results).)

## The 61 equivalent mutants
Each reason was checked against the mutant's diff ([survivor-diffs.txt](survivor-diffs.txt)) and the final code. Mutant numbers are run 3's.

| function (mutants) | n | why the result cannot change |
|---|---|---|
| `np.asarray(x, dtype=float)` becomes `dtype=None` or loses the argument, and `pd.Series(..., dtype="float64")` / `.astype("float64")` likewise: `_market_variance` (3, 5, 8, 10), `equilibrium_prior` (3, 5, 8, 10, 38, 40), `market_betas` (8, 10, 13, 15, 17, 19), `_pseudo_inverse` (14, 16), `bl_posterior` (8, 10, 13, 15, 18, 20, 23, 25), `idzorek_omega` (3, 5, 8, 10, 13, 15, 97, 99), `market_weights` (5, 27, 30), `momentum_tilt` (4, 7), `expected_returns` (440, 443, 449, 452) | 43 | The inputs are `float64` arrays (the module's `Array` type, mypy strict) or data that are floats; an integer input is promoted to float by the next arithmetic operation, so the result is the same number in the same dtype. Where the promotion does not happen (`bl_posterior`'s `prior` with no views returns `pi.copy()`), a test kills it (`test_bl_posterior_without_views_returns_float_arrays_of_the_right_shape`, mutants 3 and 5 of run 1). |
| `idzorek_omega` 72 | 1 | `einsum("KI,IJ,KJ->K")`: subscript labels are only names; the contraction is the same. |
| `momentum_tilt` 30 | 1 | `specific_var.reindex(None)` keeps every name, but `grinold_alpha` re-aligns `sigma_ann` on `z`'s index (its docstring), so the stock rows are the same. |
| `sectors_of` 7, 17, 26, 37, 40 | 5 | 7: with no sector columns `exposures[[]]` is an empty frame and the row is empty, as the `None` branch's row (same `DataError`); 17: the dtype of an empty `Series` is not read; 26: `math.isclose(x, 1.0)` without `abs_tol` has `rel_tol` 1e-9, the same bound as `abs_tol` 1e-9 around 1.0; 37, 40: `pd.Series(dict)` takes the dict's keys in insertion order, which are the (unique, `dict.fromkeys`-ed) symbols in order. |
| `_place` 14, 58 | 2 | `assert a and b` becomes `assert a or b`: an assert on a caller guarantee (`beta` and `w_mkt` are set together), unreachable when false. |
| `views._sessions_elapsed` 1 | 1 | `>` for `>=`: a proposal on the decision day: `calendar.sessions(d + 1, d)` is empty (`searchsorted` gives `lo >= hi`), so 0 either way. |
| `expected_returns` 77 | 1 | `pd.DataFrame(None)` is the same empty 0 x 0 frame as `pd.DataFrame(np.zeros((0, 0)))`. |
| `expected_returns` 157 | 1 | `sectors = ""` is overwritten before any use; `_place` reads `sectors` only for `sector_relative` views, and then it is assigned. |
| `expected_returns` 184 | 1 | `premium or 1.0` for `or 0.0`: `premium` is `None` only when no market is needed, and then no `total` view reads it; otherwise it is `market_sharpe` (> 0, config bound) times a positive volatility. |
| `expected_returns` 195, 197, 209 | 3 | with no placed view: `p_mat @ pi` for (0, n) x (n,) is the empty vector; `np.zeros(1)` broadcasts with the empty arrays to the empty result; `idzorek_omega` of zero rows returns the empty vector. |
| `expected_returns` 457, 468 | 2 | `if n or True` for an empty universe: a 0 x 0 `DataFrame` from the empty arrays has the same shape and no values as `empty`; only the index type differs, and nothing reads it. |
| **total** | **61** | |
