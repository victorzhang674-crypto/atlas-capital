# Stage 38 — Pod framework & Fundamental L/S pod · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** IN PROGRESS
- **Kick-off (owner's words):** "please plan, execute and audit stage 38" (2026-12-12). Planned, executed and audited in one go (inline TDD, no subagents), as the owner prefers for every stage.
- **Owner's answers before the plan (2026-12-12, chat):**
  - Calibration sample: "Top up, run all 14 (Recommended)". The 14 unfinished names run with no new name after USD 1.6 and a hard stop at USD 2.0.
  - Threshold rule: "Keep 0.55 if 20–80% open (Recommended)".
  - Both decisions were asked after a balance query on 2026-12-12 returned 4.84 CNY (`is_available: true`), enough for about 6 of the 14 names.
- **Gate check:** Stage 37 is DONE ([verification.md](../stage-37-screening-funnel/verification.md) says ALL CRITERIA VERIFIED; `PROGRESS.md` box ticked). `uv run pytest -q` on the clean worktree at `9b9d28b` (= `main` = `origin/main`): **8307 passed, 87 deselected, exit 0** (13 min 02 s, serial) (`artifacts/gate-pytest.txt`), 2026-12-12.
- **Readings R9 (config defaults):** `tests/unit/core/test_config.py::test_repo_backtest_profile_fully_populated` requires the shipped pod files to equal the code defaults, so `_default_pods()` mirrors `fundamental_ls.yaml` (as `fund.yaml` mirrors the Stage 37 defaults). The threshold is still read only through `AtlasConfig`, never hard-coded in pod logic; a change to it changes the YAML and its mirrored default together.

## Collisions with the overall plan
None. Spec §7 lists `PodProposal{pod, as_of, views[…], target_weights?, rationale}`. The brief adds `exits[]`. That extends the contract and contradicts nothing (D1). The threshold (0.55) comes from the brief only. Brief note 1 says how to set it (D11), with the owner's answers above. Readings R1–R8 are logged in `PROGRESS.md › Decisions log`.

## Readings (where the brief leaves a choice)
- **R1 Agent trust.** No trust weights exist before Stage 54 (`performance/trust.py`). The view confidence is `min(1, conviction × trust)`. Here `trust` is the trust of the agent that wrote the conviction, the Research Director (`research_director`). It is read from a mapping passed in (Stage 54 fills it); a missing agent gets `pods.fundamental_ls.pm.default_trust` (1.0, the Stage 41 brief's default). Stage 41 scales each view by the trust of the *pod* that sent it, a different weight, so nothing is counted twice. Stage 41's brief is told in the Backlog.
- **R2 Book and P&L before accounting.** Stage 52 builds the ledger. Until then:
  - `PodBook` is a value object of signed weights (fractions of NAV) attributed to one pod. `PodBook.from_positions` builds it from `Position`s tagged with the pod, prices and the NAV: the hook Stage 52 calls;
  - `PodPnLTracker` takes a NAV-equivalent mark per day and keeps P&L, high-water mark and drawdown: the hook Stage 52 fills.
  - No pod stop rules here: spec §9's −8% / −12% belong to Stages 45/49.
- **R3 Annualising.** `View.exp_return = (1 + p50) ** (252 / horizon_days) − 1`, the formula the `View` contract already documents (thesis p50 is the simple return over the thesis horizon). The view's horizon is the thesis horizon, clipped to the mandate (R8). Stage 41 clips |μ| ≤ 50% and shrinks short horizons, so no extra clip is added here.
- **R4 Which quantity the open threshold applies to.** The thesis conviction, before trust (owner, 2026-12-12, in the question's wording). Trust changes sizing (through confidence), not eligibility.
- **R5 A failed macro outlook (Codex A8 residual → 38).** The PM's outlook input is a `MacroOutlook` or a result carrying `low_quality` (`OutlookResult`). When it is `low_quality`, the prompt does not show its sector tilts or asset views. It says the outlook failed its checks and only its narrative is shown, marked as unreliable. The failed outlook's directional content never reaches the pod's decision.
- **R6 Held names whose thesis changed.** These hold for a name the pod holds; each is decided by code, not by the model:
  - thesis INVALIDATED, EXPIRED or CLOSED, or no thesis at all → **exit** (acceptance: "invalidated theses always exit");
  - ACTIVE FLAT thesis → **exit**: FLAT means "no position has an edge" (Stage 36 prompt). Brief note 2 asks for this to be decided and tested;
  - ACTIVE thesis whose direction is the opposite of the position (a flip) → the name is a new candidate in the new direction. If it may open (D5) and the PM opens it, the view carries the new sign. Otherwise it exits. A ticker is never both a view and an exit (D1 validator);
  - ACTIVE thesis in the held direction → a **hold** the PM may keep or exit. No hold threshold: a held name stays while its thesis does (Stage 36's daily review expires and invalidates theses).
- **R7 What the PM model decides.** The model only chooses. It sees the eligible candidates and the discretionary holds, with their evidence:
  - for each candidate, OPEN or SKIP; for each hold, HOLD or EXIT;
  - each choice with a reason and cited evidence.
  Every number in the proposal comes from code: the direction and p50 from the thesis, the confidence from conviction × trust, the horizon from the thesis and the mandate. Rules applied after the model:
  - an OPEN on a name it was not offered is a check problem (repair turn, then dropped);
  - a forced exit cannot be overruled;
  - a `low_quality` answer opens nothing (no new risk), but its exits stand;
  - a failed PM run (`LLMError`, including `BudgetExceeded`) opens nothing; holds stay, forced exits stand. The failure is logged and recorded in the report and the audit event. Other exceptions propagate.
  - With nothing to decide (no candidate and no discretionary hold) the model is not called (cost 0).
- **R8 Mandate horizon.** Spec §8 gives the Fundamental L/S pod 1–6 months: `min_horizon_days` 21, `max_horizon_days` 126. The Director writes 5–126. A view outside the band gets its horizon clipped to it, with the same annual rate (clipped and logged, as the brief says).

## Decisions
- **D1 Contract** (`atlas.core.types.portfolio.PodProposal`):
  - new field `exits: tuple[Symbol, ...] = ()`: names the pod wants at zero;
  - validators: view tickers unique; exits unique; no ticker in both views and exits; no `target_weights` key in exits.
  - Existing users of `PodProposal` (tests only) keep working.
- **D2 Config** (`atlas.core.config`):
  - `PodConfig.mandate: PodMandate`, defaults permissive: long and short allowed, `max_names` 50, `max_gross` 2.0, horizon 1–504. The four other pod files keep these defaults until Stages 39/40 set theirs (Backlog line);
  - `PodMandate` fields: `long_allowed`, `short_allowed` (not both false), `max_names` ≥ 1, `max_gross` in (0, 4], `min_horizon_days` ≤ `max_horizon_days`;
  - `PodConfig.pm: PodPMConfig | None = None`: the LLM PM's settings, for the Fundamental, Macro and Event pods (spec §6);
  - `PodPMConfig` fields:
    - `min_conviction_open` 0.40 (in [0, 1], R4; calibrated by D11 on 2026-12-12, was 0.55);
    - `max_open_age_days` 5 (sessions; a thesis older than this does not open: the PM opens on fresh research, and an older name comes back through the screen's rotation);
    - `pair_within_sector` true;
    - `default_trust` 1.0 (in (0, 2]);
    - `memory_k` 3;
    - `rationale_max_chars` 1500;
  - `config/pods/fundamental_ls.yaml` gets the mandate (long and short, `max_names` 30, `max_gross` 0.60 = the 30% risk budget × the fund's 200% gross limit, horizon 21–126) and `pm`, every key commented.
- **D3 Pod base** (`atlas.agents.pods.base`):
  - `PodBook` (frozen dataclass: `pod`, `as_of`, `weights` signed, finite, non-zero), with `held`, `side(symbol)`, `gross`, `net`, `empty`, `from_positions`;
  - `PodPnL` and `PodPnLTracker` (R2): marks in `Decimal`, one per strictly later day, positive NAV-equivalent; `pnl` = mark − first mark; `drawdown` = mark / high-water mark − 1 (≤ 0, float);
  - `PodContext` (frozen dataclass: `view`, `run_id`, `memory`, `registry`, `outlook`, `trust`, `triggered`);
  - `Pod` (abstract), built from `pod_id`, `PodConfig`, optional `book`, `tracker` and `audit`. It exposes:
    - properties `name`, `mandate`, `risk_budget`, `rebalance`, `universe`;
    - `book` and `set_book`; `pnl()`;
    - `is_due(day, calendar, *, triggered=False)`: daily → every session; weekly → the first session of each ISO week, or `triggered`; event → `triggered` only;
    - `propose(ctx) -> PodProposal` and `propose_report(ctx) -> ProposalReport`, a template method: `draft(ctx)` (abstract) → `apply_mandate` → log every clip → `PROPOSAL` audit event when an `AuditLog` is given.
  - Proposal ids are a digest of (pod, day), so a replay writes the same id.
- **D4 Mandate validator** (`atlas.agents.pods.mandate`):
  - `apply_mandate(proposal, mandate, *, universe, book) -> MandateResult{proposal, clips}`, where each `Clip` is `{ticker, rule, detail}`;
  - rules, in order:
    1. a view or weight outside the universe → dropped;
    2. a direction the mandate does not allow (the sign of `exp_return` or of the weight) → dropped;
    3. a horizon outside the band → clipped (R8);
    4. views beyond `max_names` → the lowest confidence dropped (ties: ticker);
    5. weights beyond `max_names` → the smallest |w| dropped;
    6. gross weights over `max_gross` → all scaled by `max_gross / gross`;
    7. exits of names not held → dropped;
    8. a held name dropped by rules 1, 2, 4 or 5, or held outside the universe with no view → added to `exits`;
  - `mandate_violations(proposal, mandate, *, universe, book) -> tuple[str, ...]` is the checker. The acceptance criterion "proposals always satisfy the mandate" is tested as a property (hypothesis): `mandate_violations(apply_mandate(p).proposal) == ()` for random proposals and books.
- **D5 Fundamental L/S rules** (`atlas.agents.pods.fundamental_ls`, pure functions):
  - `annualised(p50, horizon_days)` (R3);
  - `view_from_thesis(thesis, trust)`;
  - `build_slate(book, records, *, day, sessions_since, cfg, mandate, universe) -> Slate{holds, forced_exits{ticker: reason}, candidates, ineligible{ticker: reason}}`. A candidate is an ACTIVE non-FLAT thesis on a name not held (or a flip, R6) that:
    - is in the universe;
    - is on an allowed side;
    - has conviction ≥ `min_conviction_open` (with 1e-9 tolerance);
    - has an age (sessions since `thesis.as_of`) ≤ `max_open_age_days`;
  - `select_opens(chosen, holds, *, slots, sectors, pair)`. Slots = `max_names` − holds kept. If the chosen opens do not fit:
    - with `pair` on, units go in this order: same-sector long/short pairs among the chosen (the k-th strongest long with the k-th strongest short of a sector), and chosen names that pair with an opposite-side hold in their sector, first, by their weaker confidence; then single names by confidence; ties by ticker. A pair goes in only when both fit;
    - with `pair` off, by confidence;
  - `decide(slate, draft, *, low_quality, trust, …) -> PodProposal` applies R6/R7: forced exits; model EXITs of holds; holds kept; opens via `select_opens`.
- **D6 PM agent** (`FundamentalPM(BaseAgent[PMDraft])`, deep tier, no tools, prompt `pod_fundamental_ls.j2` v1):
  - `PMDraft{decisions[{ticker, action ∈ OPEN|SKIP|HOLD|EXIT, reason, evidence_ids}], rationale}`;
  - evidence items, all stamped cutoff − 1 µs:
    - `thesis:<id>:v<version>`: the thesis line (direction, conviction, p10/p50/p90, horizon, age, kill criteria, rationale clipped);
    - `book:<symbol>`: held side and weight;
    - `macro:tilt:<sector>`: only when the outlook is not `low_quality`, R5;
    - `pod:pnl`: P&L, drawdown, or "no history";
  - lessons and its own episodes recalled point in time (`memory_k`);
  - `check_output` problems: a ticker not offered, a decision missing or repeated, the wrong action kind (OPEN on a hold, HOLD on a candidate), a rationale over the limit. One repair turn; problems left make it `low_quality` (R7).
- **D7 `FundamentalLSPod(Pod)`**:
  - `draft(ctx)` reads the registry point in time: `active(as_of=day)` for candidates, `current(t, as_of=day)` for each held name; the universe is `view.universe(pod.universe)`; sectors come from `view.sector`;
  - it builds the slate, runs the PM only when there is something to decide, and decides (D5).
  - Its report carries the PM status (`ok` / `low_quality` / `failed` / `skipped`), the slate and the clips.
  - Pod-level P&L input: `pnl()`.
- **D8 Registry** (`atlas.agents.pods.registry`):
  - `PodFactory = Callable[[str, PodConfig, AtlasConfig], Pod]`;
  - `build_pods(config, factories) -> PodRegistry` returns the enabled pods that have a factory, in config order;
  - `disabled` and `unimplemented` are listed and logged. The other four pods have no factory before Stages 39/40, so they are listed as `unimplemented`, not errors;
  - a `fundamental_ls` pod without a `pm` section is a `ConfigError`;
  - `fundamental_ls_factory(gateway, **agent_kwargs)` is provided.
- **D9 Audit.** `EventType.PROPOSAL` (it exists): actor = pod id, payload = the proposal, the clips, the PM status.
- **D10 Scope kept out.** No CLI or graph node (Stage 55). No pod stop rules (45/49). No BL, sizing or hedging (41–43). No proposal store beyond the audit event (Stage 53 scores predictions).
- **D11 Threshold calibration** (brief note 1; owner's answers above; written before the sample is run or read):
  - **Sample:** the 14 names of the pre-registered sample of 2026-11-24 (Stage 36 worklog, 2026-12-10) that failed on HTTP 402: GD, HAS, HBAN, ILMN, IR, ITW, KDP, MRNA, NI, NVDA, PM, Q, RSG, WYNN. They are picked by the same rule (`sample.json`, unchanged) and run with the same script, settings and code. `src/` and `config/` are unchanged since that run: `git diff f90e1af..HEAD -- src config` is empty. Their theses are pooled with the 4 completed on 2026-12-10 (ADI, CL, EVRG, EXC) into one sample of up to 18 theses.
  - **Amended stop rules** (owner, 2026-12-12):
    - no new name once the run's spend reaches USD 1.6;
    - hard stop USD 2.0 (`llm.budgets.daily_usd`);
    - a failed name is recorded, never retried;
    - nothing is changed during or because of the run.
  - Output goes to this stage's `artifacts/calibration-sample/`. The Stage 36 folder stays as it was.
  - **The run waits for the top-up:**
    - it starts only when the balance query shows at least 11.5 CNY (about USD 1.6, the no-new-name point);
    - until then Tasks 2–8 go ahead. They do not depend on the value: it lives in config and stays 0.55 until D11 says otherwise.
  - **Rule (owner):**
    - let N be the non-FLAT theses of the pooled sample and s the share of them with conviction ≥ 0.55;
    - if 0.20 ≤ s ≤ 0.80, the threshold stays 0.55;
    - otherwise it becomes the median conviction of the N non-FLAT theses (the mean of the two middle values when N is even), rounded to the nearest 0.05 (halves up).
  - **Minimum sample:** the rule applies only when N ≥ 8. With fewer, the stage asks the owner.
  - **Also reported, not used:**
    - the direction mix;
    - how many theses sit at their conviction cap (`conviction_floor` + `conviction_slope` × |balance|, within 0.005);
    - the share at or above 0.55 among all theses.
  - Never tuned on returns or the hold-out.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 0 — Gate and records
- [x] `uv sync`; `uv run pytest -q` green on the clean worktree (`artifacts/gate-pytest.txt`: 8307 passed, 87 deselected, exit 0); Stage 37 `verification.md` says ALL CRITERIA VERIFIED
- [x] Stage folder from the template; `worklog.md` entry with the owner's answers; `PROGRESS.md` Stage 38 `IN PROGRESS`; Decisions log R1–R9, D11

### Task 1 — Calibration sample: pre-registration and run (D11)
- Files: `artifacts/calibration-sample.py` (steps `run`, `pool`, reusing the Stage 36 script's functions by path), `artifacts/calibration-sample/`
- [x] Pre-registration written in `worklog.md` (D11 verbatim) and committed before any live call (commit `stage-38 (part 1)`)
- [x] Balance query; if below 11.5 CNY, record it and continue with Task 2 (return here when topped up) — 4.84 CNY in chat 1; 14.84 CNY in chat 2 after the top-up
- [x] Dry check offline (no key): the script lists the 14 names and the stop settings, and refuses to start without the lexicon
- [x] Run in the background, the main lake read only; log `artifacts/calibration-sample-run.txt` — 14/14 theses, 0 failures, USD 0.69
- [x] `pool`: the 18-thesis summary, the rule's inputs and result (2 of 11 non-FLAT reach 0.55 = 18% → median → **0.40**); Decisions log; `worklog.md`
- [x] The value 0.40 into `config/pods/fundamental_ls.yaml` and the mirrored default (done with Task 3, chat 3)

### Task 2 — Contract: `PodProposal.exits` (D1)
- Files: modify `src/atlas/core/types/portfolio.py` · test `tests/unit/agents/pods/test_pod_contract.py`
- [x] Failing tests: default `exits` (); round-trip; each validator refuses (duplicate view ticker, duplicate exit, view and exit on one ticker, target weight on an exit) → FAIL
- [x] Implement → PASS; `tests/unit/core` types tests still pass

### Task 3 — Config: mandate and PM settings (D2)
- Files: modify `src/atlas/core/config.py`, `config/pods/fundamental_ls.yaml` · test `tests/unit/agents/pods/test_pod_config.py`
- [x] Failing tests: defaults; each bound (both sides off, max_names 0, max_gross 0 / > 4, min > max horizon, conviction outside [0, 1], trust 0); the shipped file loads with the D2 values; every key commented; other pod files load with default mandates and no `pm` → FAIL
- [x] Implement → PASS; config tests that list keys updated

### Task 4 — Pod base: book, P&L tracker, schedule, template method (D3, D9)
- Files: create `src/atlas/agents/pods/{__init__.py,base.py}` · test `tests/unit/agents/pods/test_pod_base.py`
- [x] Failing tests:
  - `PodBook` validation (NaN, zero, inf weights refused), `held` / `side` / `gross` / `net`;
  - `from_positions` (positions of other pods ignored; Decimal maths; missing price → `DataError`; NAV ≤ 0 refused);
  - tracker P&L, HWM and drawdown on a path; a day not later than the last refused; a mark ≤ 0 refused;
  - `is_due` for daily / weekly (first session of the ISO week, a holiday Monday → Tuesday) / event, and `triggered`;
  - `propose` applies the mandate and records `PROPOSAL` with the clips; the id is stable for a pod and day → FAIL
- [x] Implement → PASS

### Task 5 — Mandate validator (D4)
- Files: create `src/atlas/agents/pods/mandate.py` · test `tests/unit/agents/pods/test_mandate.py`
- [x] Failing tests:
  - one test per rule (1–8), each with its logged clip;
  - order and ties;
  - an already valid proposal comes back unchanged with no clips;
  - the hypothesis property `mandate_violations(apply(p)) == ()`, plus idempotence (`apply(apply(p)) == apply(p)`) → FAIL
- [x] Implement → PASS

### Task 6 — Registry (D8)
- Files: create `src/atlas/agents/pods/registry.py` · test `tests/unit/agents/pods/test_pod_registry.py`
- [x] Failing tests:
  - the shipped config gives `fundamental_ls` built and four unimplemented;
  - a disabled pod is not built and is listed;
  - a profile override (`enabled: false`) is honoured;
  - a `fundamental_ls` with no `pm` is a `ConfigError`;
  - the factory receives the pod id and config;
  - order follows the config → FAIL
- [x] Implement → PASS

### Task 7 — Fundamental L/S deterministic rules (D5, R3–R8)
- Files: create `src/atlas/agents/pods/fundamental_ls.py` (rules part) · test `tests/unit/agents/pods/test_fundamental_rules.py`
- [x] Failing tests:
  - `annualised` (21-day +5% → 1.05^12 − 1; negative p50; 252-day identity);
  - confidence = conviction × trust, capped at 1, default trust;
  - slate: INVALIDATED / EXPIRED / CLOSED / missing thesis on a held name → forced exit; FLAT held → exit; FLAT not held → not a candidate; flip → candidate (or exit when it cannot open); below the threshold, at exactly 0.55, stale, outside the universe, disallowed side → ineligible with a reason;
  - `select_opens`: max names with holds; pairing (a pair beats a stronger single only when both fit; pairing with a hold; off switch; ties); `decide` with a `low_quality` draft (no opens, exits kept) and with no draft (failed PM) → FAIL
- [x] Implement → PASS

### Task 8 — Fundamental PM agent with FakeLLM (D6, D7, R5, R7)
- Files: create `src/atlas/agents/prompts/pod_fundamental_ls.j2`; extend `fundamental_ls.py` (`PMDraft`, `FundamentalPM`, `FundamentalLSPod`) · tests `tests/unit/agents/pods/test_fundamental_pm.py`, `test_fundamental_pod.py`
- [x] Failing tests:
  - prompt content (candidates and holds with their evidence ids, forced exits listed as information, tilts shown or withheld when `low_quality`, P&L, lessons recalled point in time, limits);
  - `check_output` problems and the repair turn;
  - unknown / duplicate / missing decisions;
  - the model cannot open an ineligible name;
  - no LLM call when there is nothing to decide;
  - a `BudgetExceeded` from the gateway → proposal with holds and forced exits, status `failed`, logged and audited;
  - a `ValueError` (a bug) propagates;
  - prompt version in the cache key → FAIL
- [x] Implement → PASS

### Task 9 — Integration: theses from fixture → proposal (brief Task 3, note 2)
- Files: test `tests/integration/test_fundamental_pod_fixture.py` (marked `integration`) and `tests/unit/agents/pods/test_fundamental_scenarios.py`
- [x] The recorded Stage 36 theses (AAPL LONG 0.55, JPM FLAT 0.25, XOM LONG 0.45, from the fixture bundles) through a registry and a FakeLLM PM → AAPL opens, JPM and XOM do not (with 0.55; the test reads the configured value). Since D11 (0.40): AAPL and XOM open, JPM (FLAT) does not
- [x] Synthetic theses (brief note 2), each through the whole pod:
  - a SHORT above and below the threshold;
  - an INVALIDATED SHORT that is held (exits);
  - a FLAT thesis (opens nothing; held → exits);
  - a long and a short in one sector (the pairing rule);
  - every proposal passes `mandate_violations`
- [x] Run → PASS

### Task 10 — Verification, audit, records
- [x] `uv run pytest tests/unit/agents/pods -q` (brief Verify), `uv run pytest -q`, `make check`, `make test-integration`, coverage of `src/atlas/agents/pods`, a mutation run on `src/atlas/agents/pods` (mutmut, as Stages 29–37) with survivors classified
- [x] Self-audit: re-read the brief and spec §3/§8 against the code (A-items in `worklog.md`, fixed test-first)
- [x] `verification.md` (every criterion with evidence), `PROGRESS.md` handoff, Backlog lines (Stage 39/40 mandates, Stage 41 trust note), docs page `docs/pods.md`
- [ ] Commit `stage-38: Pod framework & Fundamental L/S pod`, merge into `main`, merged-result checks, push, CI (Rule 6A)
