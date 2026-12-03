# Stage 34 — Quant analyst agent · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** DONE 2026-12-02, merged into `main` at `72f0954` (Tasks 1–4 done in part 1; hand-off 1; Tasks 5–6 done in part 2; Task 7–8 in parts 3–4; Task 9 in parts 5–7 (hand-offs 2–3); Task 10 in parts 7–8)
- **Kick-off (owner's words):** "help me to plan, execute and audit stage 34". Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 33 is DONE ([verification.md](../stage-33-macro-economist/verification.md) says ALL CRITERIA VERIFIED); `uv run pytest -q` on the clean worktree at `413783d` → 6468 passed, 86 deselected, exit 0 in 8 min 49 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt), 2026-12-02)

## Collisions with the overall plan
None. Roadmap row 34 (S, depends on 19, 22, 28); spec §6 "Quant Analyst | LLM (explains signals and factor risk) | quick | `AnalystReport`"; spec §7 `AnalystReport{ticker, as_of, analyst, summary, signals[{name, direction, strength, evidence_ids}], risks[], confidence}`. The brief's three signals ride in `AnalystReport.signals`, so no new output type is needed (D4).

## Decisions (recorded in PROGRESS.md › Decisions log)

- **D1 Where the numbers come from: `QuantInputs`, made once per decision day.** The quant layer is deterministic and universe-wide (a name's alpha percentile, its momentum decile, its pairs all need the whole cross-section), so it is computed once per as-of, not once per symbol. New `atlas.quant.agent_inputs` (deterministic quant code, outside the agent package): the frozen `QuantInputs{as_of, multifactor (Stage 22 alpha frame), components (the name x component cleaned z-scores), weights, weight_source, risk_model (Stage 19 `RiskModel` or None), factor_returns (sessions x factors, or None), coverage (each scored member's share of the composite weight with a component value), pairs (the Stage 23 `PairsSnapshot.table`, one row per selected pair, or None), missing (piece -> reason)}`; `save(folder)` / `QuantInputs.read(folder)` write and read it as parquet + JSON (the recorded fixture, D9); `build_quant_inputs(view, *, risk_model, factor_returns, pairs, factor_store, compute_pairs)` computes the alpha part from the view (Stage 22's `component_frame` + `predict_components`, one panel) and the pairs snapshot (Stage 23's `pairs_snapshot`, unless given or `compute_pairs` is false); `load_quant_inputs(lake, view, ...)` reads the Stage 19 stores point in time (`RiskModelStore.read_snapshot(as_of)`, `read_factor_returns(as_of)`) and the Stage 16 factor cache, then builds. The agent takes `inputs["quant"]` (a `QuantInputs` of the decision day; another day or type is a `ConfigError` before any LLM call); without it, its `prepare` builds one from the view **with no risk model** (agent code reads only through `DataView`; the stores need the lake), and the factor and crowding tools then show a `gap:` item that says so. Rejected: rebuilding the risk model from the view in the agent (needs a year of daily cross-sectional regressions per run: minutes on the real lake, and a second risk model that could differ from the stored one the portfolio uses); reading the stores from agent code (breaks the DataView rule).
- **D2 PEAD per name.** `get_alpha_scores` shows the name's latest earnings reaction details (window end, CAR, sessions since, decay) next to the score. Stage 22's `PEADModel.predict` loop body becomes a shared `latest_reaction(view, symbol, calendar)` helper used by both, so the tool and the model cannot disagree (a refactor of a Stage 22 file, recorded as a deviation; behaviour unchanged, its tests unchanged).
- **D3 Tools** (`atlas.agents.tools.quant_tools`, `QUANT_TOOLS`, brief order; each takes `symbol`, so the model may compare a peer):
  - `get_alpha_scores` → `qalpha:<SYM>:<day>:multifactor` (composite z, rank and percentile among the names scored, expected residual return % a year at the model's horizon, confidence, weight source; each component's z and weight) and `qalpha:<SYM>:<day>:pead` (window end date, CAR %, sessions since, decay, score, expected abnormal drift % a year, confidence; or "no live reaction").
  - `get_factor_exposures` → `qrisk:<SYM>:<day>` (the risk model's data date; market, sector and every style exposure; specific, factor and total vol annualised %; factor share of the name's variance %; the `top_factor_contributions` largest factor variance contributions, % of variance).
  - `get_crowding` → `qcrowd:<SYM>:<day>` (the crowding factor's (`momentum`) daily return vol over the last `crowding_short_sessions` and `crowding_long_sessions` sessions, annualised %, their ratio vs `crowding_vol_ratio`; the name's percentile rank of momentum exposure among the risk model's stocks vs `crowding_top_quantile`; the flag = spike **and** top decile, the brief's rule).
  - `get_pair_relationships` → one `qpair:<pair_id>:<day>` per selected pair holding the name (partner, sector, hedge ratio, half-life, p-value, spread z, state, expected return % a year, confidence), or `qpair:<SYM>:<day>:none`.
  - Missing pieces → `gap:quant:<SYM>:<day>:<piece>` with the reason (no risk model known at the as-of, name dropped by the risk model and why, too few factor-return sessions, not scored by the multi-factor model and why). A blocked symbol, or one the universe never held, is a `DataError` (an error text for a peer call; the run's own symbol fails the run: no report, no new risk).
  - Computed items are timed one microsecond before the cutoff (as every agent's).
- **D4 Output and the deterministic pre-summary.** The output is a plain `AnalystReport` whose signals are exactly `quant_score`, `factor_risk_notes`, `crowding_flag` (the brief). `quant_summary(view, inputs, symbol)` computes them deterministically and the prefetch shows them as one item, `qsum:<SYM>:<day>` ("numbers fixed; do not change"):
  - `quant_score` = clip(combined / `full_score_return`, -1, 1), rounded to 2 decimals, where combined = the confidence-weighted mean of the expected annualised returns of the models that score the name (multi-factor residual, PEAD abnormal drift: Stage 22 calibrated both into annualised fractions); LONG if ≥ `min_signal`, SHORT if ≤ -`min_signal`, else FLAT; strength = |score|. No model scores the name → FLAT, 0, and the report's confidence is at most `no_alpha_confidence_cap`.
  - `factor_risk_notes`: FLAT, strength = the factor share of the name's variance (x'Fx / (x'Fx + d)), 2 decimals; no risk model → 0.
  - `crowding_flag`: FLAT, strength 1.00 when flagged, else 0.00 (unknown → 0.00 with its `gap:` item).
  - Every number is rounded once when computed and the same rounded value is printed and used, so the text and the signals agree exactly.
- **D5 The number validator (the brief's acceptance criterion).** `number_problems`: (a) the signals are exactly the three names, each with the deterministic direction and strength (exact equality) and citing the `qsum:` item; (b) every number written in the summary and the risks is stated, **with its sign and value exactly** (no rounding, unlike Stage 29's `grounding_problems`), by an item cited in the same sentence. Signs: a `-`/`−`/`+` directly before a number and not after a letter, digit or `_` is its sign (`-1.23`, `−0.4`; `12-1` and `momentum_12_1` are unsigned); an unsigned number must match a non-negative one. ISO dates are left out (a date's year may be written). It runs in `check_output`/`check_evidence` (one repair turn; left problems make the report `low_quality`) and is **enforced** in `finalize_with_evidence`: the signals are always replaced by the deterministic ones; when number problems remain, the summary is replaced by the deterministic fallback (each section from its items' own text, every sentence tagged) and risks with a wrong number are dropped. So every report that leaves the agent states only the tools' numbers.
- **D6 Other checks.** `ticker`, `as_of`, `analyst`; the summary's five labelled sections in order (`Alpha scores`, `Factor exposures`, `Crowding`, `Pair relationships`, `Bottom line`); every sentence with a number cites (Stage 29's `uncited_numbers`).
- **D7 Point in time.** `QuantInputs.as_of` must be the view's decision day; the risk model's data date and every factor-return session must be before it (`LookAheadError` otherwise, checked when built and when given); pairs and alpha come from the same view. A dirty lake (rows known only after the cutoff) must give exactly the clean lake's evidence.
- **D8 Defaults** (`config/fund.yaml › agents.quant`): `full_score_return` 0.05 (5% a year = full score), `min_signal` 0.10, `crowding_short_sessions` 21, `crowding_long_sessions` 252, `crowding_vol_ratio` 1.5, `crowding_top_quantile` 0.9, `top_factor_contributions` 3, `compute_pairs` true, `no_alpha_confidence_cap` 0.3. Validated (short < long, quantile in (0.5, 1), ratio > 1). The crowding factor is the risk model's `momentum` style by the brief's definition ("momentum crowding proxy"): a named constant, not a setting.
- **D9 Recorded fixture (quality, as Stages 29–33).** AAPL as of 2024-05-01 (Stages 29/32's day): `load_quant_inputs` on the main lake, saved as a fixture (the name's rows and the cross-sections the tools rank on), the quick tier run live once, its cache exported, replayed offline with no lake and no key. **Pre-registered before recording:** the recorded report passes the number validator with status `ok` (no fallback).

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Config `agents.quant` (D8)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml` · test `tests/unit/agents/research/test_quant_config.py`
- [x] Failing tests: defaults; bounds; `fund.yaml` equals the defaults; every key commented
- [x] Run → FAIL · implement · run → PASS

### Task 2 — PEAD helper (D2)
- Files: modify `src/atlas/quant/alpha/pead.py` · test `tests/unit/quant/alpha/test_alpha_pead.py`
- [x] Failing test: `latest_reaction` gives (car, age) of the newest known reaction, None without one or with a NaN CAR; `PEADModel.predict` unchanged (existing tests)
- [x] Run → FAIL · implement · run → PASS

### Task 3 — `QuantInputs` (D1, D7)
- Files: create `src/atlas/quant/agent_inputs.py` · test `tests/unit/agents/research/test_quant_inputs.py` (next to the world it needs), world `tests/unit/agents/research/quant_world.py`
- [x] Test world: Stage 30's bars world plus sectors, earnings reactions of two names, a hand-made risk model and factor-return history written to the Stage 19 store, a dirty copy with rows after the cutoff
- [x] Failing tests: save/read round trip equal; built alpha equals `MultiFactorModel.predict`; given pieces kept; missing pieces listed with reasons; another day refused; look-ahead risk model / factor returns refused; `load_quant_inputs` reads the stores point in time (dirty == clean); `compute_pairs=False`
- [x] Run → FAIL · implement · run → PASS

### Task 4 — Tools (D3)
- Files: create `src/atlas/agents/tools/quant_tools.py`, modify `src/atlas/agents/tools/__init__.py` docstring · tests `tests/unit/agents/research/test_quant_tools.py`, `test_quant_tools_pit.py`
- [x] Failing tests: each item hand-computed (composite z, rank, percentile, exp return, components; PEAD fields; exposures, vols, factor share, top contributions; crowding vols, ratio, percentile, flag on/off/unknown; pairs per pair and none); gaps; blocked / unknown symbol `DataError`; prefetch order; four `Tool`s; dirty lake == clean lake, every item before the cutoff
- [x] Run → FAIL · implement · run → PASS

### Task 5 — Deterministic pre-summary and the number validator (D4, D5)
- Files: create `src/atlas/agents/research/quant.py` (part) · test `tests/unit/agents/research/test_quant.py`
- [x] Failing tests: `quant_summary` hand-computed (blend, clip, rounding, LONG/SHORT/FLAT edges, no model, no risk model); signed number extraction; `exact_number_problems` (rounded, sign-flipped, unsigned-for-negative, uncited, other item's number, ISO dates, years); signal problems (missing, extra, wrong direction/strength, not citing `qsum:`)
- [x] Run → FAIL · implement · run → PASS

### Task 6 — The agent, prompt and enforcement (D4–D6)
- Files: `src/atlas/agents/research/quant.py`, `src/atlas/agents/prompts/quant_analyst.j2`, `src/atlas/agents/research/__init__.py` · tests `test_quant.py`
- [x] Failing tests (FakeLLM): a good answer passes with status ok and the numbers kept; a changed number → repair turn → fixed → ok; still wrong → low_quality, summary replaced by the fallback, bad risks dropped, signals deterministic; inputs given / built / wrong day / wrong type; no-alpha confidence cap; prompt renders every section and the summary item; registry; blocked symbol fails the run
- [x] Run → FAIL · implement · run → PASS

### Task 7 — Recorded fixture (D9)
- Files: `tests/unit/agents/research/recorded_quant.py`, `test_quant_live.py`, `tests/fixtures/recorded/stage-34-quant-2024-05-01/`, `artifacts/record_quant.py`
- [x] Pre-register the criterion (above) in the worklog before recording; record live (DeepSeek quick tier); export; offline replay test asserts status ok and exact numbers
- [x] Run → PASS offline with no lake and no key

### Task 8 — Docs and records
- [x] `docs/` page section if the agents page lists analysts; package exports and public-API tests; Backlog items (graph wiring with one `QuantInputs` per day: Stage 35/38)

### Task 9 — Audit
- [x] Self-audit against brief, spec and Rule 8 (A-items in `artifacts/audit-report.md`), fix defects test-first
- [x] Coverage of the new modules; mutation testing (mutmut 3.8.1) of `quant.py`, `quant_tools.py`, `agent_inputs.py`; survivors killed or classified

### Task 10 — Verification and git
- [x] `make check`, `uv run pytest -q`, the brief's Verify command, `make test-integration`; raw output to `artifacts/`; `verification.md`; PROGRESS.md
- [x] Commit `stage-34: Quant analyst agent`, merge into `main`, merged-result checks, push, CI
