# Stage 34 — Quant analyst agent · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## YYYY-MM-DD HH:MM — <task or step>
- Did: …
- Ran: `<command>` → <result>
- Problems / fixes: …
- Next: …

## 2026-12-02 05:10 — Rule 0, gate check, plan
- Did: read Project.md, PROGRESS.md (current stage 34, NOT STARTED; Stage 33 DONE, ALL CRITERIA VERIFIED), the brief, spec §6/§7, roadmap row 34, and the code the agent stands on (Stage 19 risk model and store, Stage 22 alpha models, Stage 23 pairs, Stage 26 `BaseAgent`, Stages 30/32/33 analysts).
- Ran: `uv sync --group dev` (fresh worktree, `UV_CACHE_DIR=$TMPDIR/uv-cache-s34`) → exit 0 (~25 min, slow download).
- Ran: `uv run pytest -q` on the clean worktree at `413783d` → 6468 passed, 86 deselected, exit 0 in 8 min 49 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)). Gate passed.
- Did: copied the template; wrote [plan.md](plan.md) (D1–D9, Tasks 1–10). No collision with the overall plan.
- Next: Task 1.

## 2026-12-02 06:10 — Task 1: config `agents.quant` (D8)
- Did: `QuantAnalystConfig` (`src/atlas/core/config.py`, `AgentsConfig.quant`, `StrictBool` import) and the commented `agents.quant` block in `config/fund.yaml`. Plan change: the crowding factor is the brief's fixed `momentum` style (a named constant), not a setting: config cannot import the risk model's style list, and the brief defines the proxy on momentum.
- Ran: `pytest tests/unit/agents/research/test_quant_config.py` → ImportError (red); after the code, with `tests/unit/core` → first `test_every_yaml_key_has_a_comment` failed (the `quant:` header line had no comment), fixed → 1107 passed.

## 2026-12-02 06:20 — Task 2: PEAD per-name helper (D2)
- Did: `LatestReaction` and `latest_reaction(view, symbol, calendar)` in `src/atlas/quant/alpha/pead.py`, exported from `atlas.quant.alpha`; `PEADModel.predict` now uses it (behaviour unchanged: the existing Stage 22 tests pass unchanged).
- Ran: 3 new tests → ImportError (red) → 76 passed. Dead end: a lake row with a null `car` is refused by the schema (`car` is non-nullable), so the helper's NaN branch is tested through a stub view.

## 2026-12-02 06:45 — Task 3: `QuantInputs` (D1, D7)
- Did: `src/atlas/quant/agent_inputs.py` (`QuantInputs`, `build_quant_inputs`, `load_quant_inputs`, `save`/`read`); test world `tests/unit/agents/research/quant_world.py` (Stage 30's bars + reactions + a hand-made risk model and factor returns in the Stage 19 store; dirty copy with rows after the cutoff); `qworld` fixture; tests in `tests/unit/agents/research/test_quant_inputs.py` (next to the world; the plan said `tests/unit/quant/`, which cannot import the world module).
- Process note (honest): the module was drafted before its tests; it was moved aside, the tests written and run red (`ModuleNotFoundError`), then restored.
- Problems / fixes: (1) `RiskModel.exposures` etc. are properties, not methods; (2) my dirty world wrote factor returns *before* the clean history's start (a world bug, it made dirty ≠ clean) — now only sessions after `LAST`; (3) pandas 3 reads a string index back as `StringDtype`: `read` restores `object` for the index; the round-trip test allows parquet's datetime unit change (s → ms) and checks the dates themselves.
- Ran: → 13 passed (with Tasks 1–2: 111 passed).

## 2026-12-02 07:30 — Task 4: the four tools and the deterministic summary (D3, D4)
- Did: `src/atlas/agents/tools/quant_tools.py`: `get_alpha_scores` (`qalpha:` multifactor + PEAD items), `get_factor_exposures` (`qrisk:`), `get_crowding` (`qcrowd:`, momentum vol 21 vs 252 sessions, ratio ≥ 1.5, momentum-exposure percentile ≥ 90%), `get_pair_relationships` (`qpair:<SYM>:<day>:<PARTNER>` / `:none`), `gap:<SYM>:<day>:<tool>` items, `quant_summary` (`qsum:` item + the three deterministic signals), `prefetch`, `QUANT_TOOLS`. Numbers are rounded once where computed; text and signals use the same values (a value rounding to zero is written `+0.00`). Evidence ids use the partner symbol, since `~` (in pair ids) is not an evidence-id character.
- Tests: `test_quant_tools.py` (22: hand-computed risk of UPP — total 41.4%, factor 26.6%, specific 31.7%, share 41.3%, contributions momentum +16.3%, market +14.7%, Industrials +5.9% — checked numerically before writing; PEAD fresh/older/decayed/none/non-member; crowding on/off/no-spike/gaps; pairs long/short/flat/none/gap; summary LONG/SHORT/FLAT edges, cut at 1, no model, zero confidence, -0.00; prefetch order; tools; inputs checks), `test_quant_tools_pit.py` (5 symbols: dirty == clean, all items before the cutoff). `pairs_table` moved into `quant_world.py`.
- Ran: red (`ImportError`) → 34 passed first run; then ruff format (5 files), ruff (2 fixes: `__all__` order, a test assertion), mypy (11 `float(Series|Any)` errors → `_f` helper) → `make test` → 6529 passed + 3 timing passed, exit 0 ([artifacts/part1-make-test.txt](artifacts/part1-make-test.txt)); ruff, format, mypy clean.
- Next: context guard at 60% → commit part 1, hand-off 1, continue in a new chat from Task 5.
