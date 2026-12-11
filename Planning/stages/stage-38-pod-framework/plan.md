# Stage 38 — Pod framework & Fundamental L/S pod · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Gate check:** Stage 37 is DONE ([verification.md](../stage-37-screening-funnel/verification.md): ALL CRITERIA VERIFIED); `uv run pytest -q` → 8307 passed, 87 deselected (live/llm), exit 0 (2026-12-11, [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt))
- **Branch:** `claude/musing-dewdney-1bcc3f` (this session's worktree branch, level with `main` at `9b9d28b` when the stage started; CI green on it).
- **Owner's words (2026-12-10 / 2026-12-11):** "Run a new sample first" (calibrate 0.55 before relying on it); "Topped up, approved" (the spend of about USD 1.4 for the 14 unfinished names, no new name after USD 1.5, hard stop USD 2.0, and the calibration rule proposed in chat, task 1 below).

## Collisions with the overall plan
None found. The brief's "min conviction to open (0.55)" is not in the roadmap or the design spec; brief note 1 (owner-approved, 2026-12-09) says it is calibrated before use. Task 1 does that; the value that results replaces 0.55 in `config/pods/fundamental_ls.yaml` and is logged in the Decisions log.

## Design decisions
- **D1 — Mandate in the pod config.** `PodConfig` (all five pod files) gains `mandate: PodMandate{long_allowed, short_allowed, max_names, max_gross, min_horizon_days, max_horizon_days}`, with typed defaults and validation (`max_gross` in (0, 2], `max_names` ≥ 1, horizons ordered, at least one side allowed). The universe stays `PodConfig.universe` (point-in-time membership through `DataView`). Each pod file states its mandate (spec §8 horizons: Fundamental 1–6 months = 21–126 trading days).
- **D2 — Thesis-driven open rules.** `PodConfig.open_rules: OpenRules | None` for thesis-driven pods: `min_conviction` (the calibrated value, task 1), `pair_within_sector` (bool), `agent_trust` (the PM's trust weight until the learning loop exists, Stage 54; default 1.0). The open gate compares the **thesis conviction** (not conviction × trust): trust scales the view's confidence (sizing), the gate asks whether the research itself is strong enough. Recorded in the Decisions log.
- **D3 — Numbers are deterministic, the LLM chooses.** The PM agent (deep tier, `BaseAgent[PMDraft]`, no tools) sees the active theses (with their eligibility under the rules), the pod book, the macro outlook's sector tilts, the pod's P&L and drawdown, and recalled lessons; it returns which eligible theses to act on (`opens`, `holds`), which held names to `exit` (with a reason), and a rationale. `exp_return` = the thesis p50 annualised (`(1 + p50) ** (252 / horizon) - 1`), `confidence` = conviction × agent trust, `horizon_days` = the thesis horizon: computed in code from the thesis, never taken from the model. A ticker the model names that is not an eligible thesis is a check problem (one repair turn), then dropped and logged.
- **D4 — Deterministic rules after the model** (`fundamental_ls.apply_rules`, pure): (a) a held name whose thesis is INVALIDATED (or EXPIRED / CLOSED, or no thesis at all) always exits; (b) a held name whose thesis turned FLAT exits (a FLAT thesis says there is no edge; decided here, brief note 2); (c) a thesis opens only if ACTIVE, non-FLAT and conviction ≥ `min_conviction`; held names with a still-ACTIVE non-FLAT thesis below the threshold are kept (the threshold gates opening, not holding; the kill criteria and the Director's revisions handle weakening); (d) direction must fit the mandate (a SHORT in a long-only pod is dropped); (e) `max_names`: holds first, then opens by conviction (ties: symbol); (f) pairing: when `pair_within_sector`, among opens of equal standing a long and a short in the same sector are preferred over an unpaired name when the name cap binds (a tie-break, never a reason to open below the threshold). Every rule outcome is logged with the ticker and the reason.
- **D5 — Mandate validator** (`mandate.clip_proposal`, pure): views on names outside the universe on `as_of`, on a disallowed side, or beyond `max_names` (lowest confidence first) are removed; horizons are clipped into range; `target_weights` are scaled down to `max_gross` and stripped of disallowed sides. It returns the clipped proposal plus a list of `Clip` records, each logged (`pod.mandate.clip`). A proposal that passes it always satisfies the mandate (property test over random proposals).
- **D6 — Pod base and registry.** `Pod` (abstract): `pod_id`, `config`, `mandate`, `risk_budget`, `rebalance`, `book: PodBook` (positions attributed to the pod, weights in fractions of NAV), `propose(ctx) -> PodProposal` (template method: `_propose` then the mandate clip), `pnl() -> PodPnL`. `PodRegistry.from_config(config, factories)` builds the enabled pods from `config.pods` (disabled ones are listed but not built); an enabled pod with no implementation is an error naming it (only `fundamental_ls` exists in this stage; the others arrive in Stages 39–41: the registry takes the factories it is given, so the fund config's other enabled pods are skipped explicitly by the caller, not silently).
- **D7 — P&L hooks.** `PodPnL{as_of, nav_contribution, cumulative_return, high_water_mark, drawdown}` with `PodPnLTracker.record(day, daily_return)` computing the drawdown from its high-water mark; the daily return comes through a `PnLSource` protocol that accounting fills in Stage 52. Until then a pod with no source reports zero P&L and no drawdown (stated in the docstring, tested).

- **D8 — `PodProposal.exits`.** The brief's `PodProposal{views, exits[], rationale}` needs an exits field the core contract lacks: `exits: tuple[Symbol, ...] = ()`, each named once, none also in a view or weight (spec §7 does not list it; an optional addition, not a conflict). Added 2026-12-11 during task 5.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Calibrate the open threshold on a pre-registered live sample (brief note 1)
- Files: `artifacts/calibration-sample.py` (steps `run`, `derive`), `artifacts/calibration-sample/` (per-name JSON, gzipped cache exports, `summary.json`, `summary.md`), `artifacts/calibration-sample-run.txt`.
- **Pre-registration (written before any live call; not edited afterwards):**
  - **Sample:** the 18 names picked by rule on 2026-11-24 in the Phase 4 checkpoint (Stage 36 worklog, 2026-12-10; `sample.json`): the 4 completed there (ADI SHORT 0.60, CL FLAT 0.25, EVRG FLAT 0.15, EXC LONG 0.30) plus the 14 that failed on HTTP 402 (GD, HAS, HBAN, ILMN, IR, ITW, KDP, MRNA, NI, NVDA, PM, Q, RSG, WYNN), run now with the same code (no `src/` or `config/` change since `f90e1af`, which ran the 4), the same settings, team and date. Names are not replaced; a name that fails is recorded and not retried.
  - **Stop rules (owner, 2026-12-11):** no new name once this run's spend reaches USD 1.5; `llm.budgets.daily_usd` = USD 2.0, the hard stop (the gateway refuses a call that could pass it). No setting, prompt or threshold changes during or because of the run. The run uses a `git archive` extract of the commit carrying this pre-registration, so edits to `src/` during the run cannot reach it.
  - **Quantity:** the thesis conviction (`InvestmentThesis.conviction`), not the view confidence (conviction × agent trust), see D2.
  - **Rule:** the threshold is the median conviction of the sample's non-FLAT theses, rounded **up** to the next 0.05; a thesis opens when conviction ≥ threshold. Intent: about half of the directional theses open. FLAT theses never open and are left out.
  - **Too few:** with fewer than 8 non-FLAT theses no value is derived; the owner is asked (0.55 is not used silently).
  - **Also reported, not used to set the value:** how many non-FLAT theses reach 0.55; how many theses sit at the conviction cap (`0.35 + 0.60 × |debate balance|`) or above it (a citing divergence note); the |balance| the threshold needs; the direction mix per bucket.
  - **Never:** tuned on backtest returns, on prices after 2026-11-24 or on the hold-out.
- [ ] Commit the pre-registration and the script (`stage-38 (part 1): ...`), then run `run` in the background from the extract; log in `artifacts/calibration-sample-run.txt`.
- [ ] Run `derive`; read the result; record sample, rule and value in `worklog.md` and the Decisions log; put the value in `config/pods/fundamental_ls.yaml` (`open_rules.min_conviction`) in Task 2.

### Task 2 — Pod config: mandate and open rules (D1, D2)
- Files: modify `src/atlas/core/config.py` (`PodMandate`, `OpenRules`, `PodConfig`), `config/pods/*.yaml`; test `tests/unit/core/test_config_pods.py` (or the existing pod config tests).
- [ ] Failing tests: the five pod files load with their mandates; invalid mandates (no side allowed, `max_gross` ≤ 0, inverted horizons, `max_names` 0) raise `ConfigError` naming the key; `open_rules.min_conviction` of `fundamental_ls` equals the task 1 value; a profile can override one mandate key.
- [ ] Implement; run → PASS; run the config test package → PASS.

### Task 3 — Pod base, book, P&L hooks and registry (D6, D7)
- Files: create `src/atlas/agents/pods/{__init__.py,base.py,registry.py}`; tests `tests/unit/agents/pods/test_base.py`, `test_registry.py`.
- [ ] Failing tests: `PodBook` holds signed weights, rejects non-finite ones, reports gross/net/names; `propose` runs the mandate clip on the subclass's proposal; `PodPnLTracker` drawdown from the high-water mark over a return series (rise, fall, new high; zero without a source); the registry builds enabled pods only, lists disabled ones, raises naming an enabled pod with no factory, and keeps config order.
- [ ] Implement; run → PASS.

### Task 4 — Mandate validator (D5)
- Files: create `src/atlas/agents/pods/mandate.py`; test `tests/unit/agents/pods/test_mandate.py`.
- [ ] Failing tests, one per clip: outside universe on `as_of` (point in time: a name that joins later is clipped), short in long-only, long in short-only, too many names (lowest confidence dropped), horizon above/below range, `target_weights` gross above `max_gross` scaled, each clip logged with pod, ticker and reason; a proposal already inside is returned unchanged; property test (hypothesis): any proposal after `clip_proposal` satisfies the mandate.
- [ ] Implement; run → PASS.

### Task 5 — Fundamental L/S rules (D3, D4) and synthetic theses (brief note 2)
- Files: create `src/atlas/agents/pods/fundamental_ls.py` (rules part), `tests/unit/agents/pods/conftest.py` (synthetic `InvestmentThesis` builders), `tests/unit/agents/pods/test_fundamental_rules.py`.
- [ ] Failing tests: view numbers from the thesis (p50 annualised, conviction × trust, horizon); INVALIDATED / EXPIRED / CLOSED / missing thesis on a held name always exits (also when the model says hold); FLAT thesis opens nothing and exits a held name; a SHORT above the threshold opens, below does not; a held name below the threshold with an ACTIVE thesis stays; `max_names` (holds first, then conviction); pairing tie-break picks the long/short pair in one sector; long-only mandate drops SHORT opens; exactly-at-threshold opens (≥); every decision logged.
- [ ] Implement; run → PASS.

### Task 6 — Fundamental PM agent with FakeLLM (D3)
- Files: `src/atlas/agents/pods/fundamental_ls.py` (agent), `src/atlas/agents/prompts/fundamental_pm.j2`, the draft schema, config `agents.fundamental_pm` (tier deep, memory_k) if needed; tests `tests/unit/agents/pods/test_fundamental_pm.py`.
- [ ] Failing tests with `FakeLLM`: prompt contains the eligible theses, the book, sector tilts, P&L/drawdown, lessons; a draft naming an ineligible ticker gets one repair turn, then the name is dropped and logged; the model cannot change view numbers; an INVALIDATED held name exits even if the draft holds it; an LLM failure fails safe (no new opens; exits still forced; the error is recorded, not swallowed); the proposal passes the mandate.
- [ ] Implement; run → PASS.

### Task 7 — Integration: recorded theses → proposal
- Files: `tests/integration/test_fundamental_pod.py` (marked `integration`), using the Stage 36 recorded theses (AAPL LONG 0.55, JPM FLAT 0.25, XOM LONG 0.45) plus synthetic SHORT/FLAT/INVALIDATED theses, with the FakeLLM.
- [ ] Failing test → implement glue → PASS: the proposal opens exactly the theses at or above the calibrated threshold, exits the invalidated name, holds nothing outside the mandate.

### Task 8 — Verification
- [ ] `uv run pytest tests/unit/agents/pods -q` (brief's Verify), `uv run pytest -q`, `make check`, `make test-integration`; output saved under `artifacts/`; `verification.md` with every acceptance criterion evidenced; docs (`docs/` pod page) updated; `PROGRESS.md`; commit `stage-38: Pod framework & Fundamental L/S pod`; merge into `main`, re-run checks on the merged result, push, CI by full SHA (Rule 6A).
