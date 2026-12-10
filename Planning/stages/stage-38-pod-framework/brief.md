# Stage 38 — Pod framework & Fundamental L/S pod
**Phase:** 5 · **Size:** L · **Depends on:** 36 · **Spec refs:** §8

## Goal
The multi-manager structure: each pod has a mandate, a risk budget, its own sub-book and a PM. Plus the first pod: **Fundamental Long/Short**, driven by LLM theses.

## In scope
- `Pod` base: `name, mandate (universe, long/short allowed, max names, max gross, horizon), risk_budget, rebalance schedule`, `propose(ctx) -> PodProposal`, `book` (positions attributed to the pod), `pnl()`
- Pod registry built from `config/pods/*.yaml`; enabled flags
- Mandate validator: proposals outside the mandate are clipped and the clip is logged
- Fundamental L/S PM agent (deep tier): inputs = active theses (longs and shorts), current pod book, macro outlook (sector tilts), the pod's P&L/drawdown, lessons; output `PodProposal{views[{ticker, exp_return (from thesis p50, horizon-adjusted to annual), confidence (thesis conviction × agent trust), horizon}], exits[], rationale}`
- Deterministic rules on top: exit when a thesis is INVALIDATED; max names; min conviction to open (0.55); pair longs vs shorts within sectors when possible (to reduce beta)
- Pod-level P&L and drawdown tracking hooks (filled by accounting in Stage 52)

## Files
`src/atlas/agents/pods/{base.py,registry.py,mandate.py,fundamental_ls.py}`, `config/pods/fundamental_ls.yaml`, prompt, tests

## Tasks
1. Pod base + registry + mandate validation (pure code).
2. Fundamental PM agent with FakeLLM; deterministic rules tests.
3. Integration: theses from fixture → proposal.

## Acceptance criteria
- Proposals always satisfy the mandate; invalidated theses always exit; offline tests pass.

## Verify
`uv run pytest tests/unit/agents/pods -q`

## Note — Phase 4 checkpoint, 2026-12-09 (added with the owner's approval: "Start items 3 and 4")
Not a change of scope. Two instructions for when this stage is planned, from the [Phase 4 checkpoint report](../stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md) (§3 finding 4, §4 Tier 2 item 4):

1. **Calibrate "min conviction to open (0.55)" before relying on it.** The 0.55 comes from this brief only (not from the roadmap or the design spec; spec principle 3 asks for *calibrated* views). The recorded theses are AAPL LONG 0.45, JPM LONG 0.40 and XOM FLAT 0.15 (Stage 36 fixtures, after the checkpoint's Tier 2 item 1): with 0.55 the pod would open nothing on any of them, and three theses cannot say how convictions are distributed. Calibrate the threshold against the conviction distribution of a recorded, pre-registered sample (the report's Tier 3 item 1: 15–20 theses on one date, names picked by rule; not yet run): write the rule down before reading the sample (for example the share of theses that should open), never tune it on backtest returns or the hold-out, and record the sample, the rule and the resulting value in this stage's `plan.md` / `worklog.md` and the Decisions log. The value lives in `config/pods/fundamental_ls.yaml`, not in code. Say which quantity the threshold applies to (the thesis conviction, or the view confidence = conviction × agent trust). If the sample has not been run when this stage starts, ask the owner (run it first, or keep 0.55 knowingly and record that).
2. **Test the pod with synthetic SHORT and FLAT theses as well as the recorded ones.** No SHORT thesis has ever been recorded and only one FLAT, so Task 3 ("theses from fixture → proposal") would test two longs and one FLAT only. Add synthetic theses (built as `InvestmentThesis` values, not live runs) for: a SHORT above and below the threshold, a SHORT that is INVALIDATED (it exits), a FLAT thesis (opens nothing; decide and test what it does to a position already held), and a long and a short in one sector (the pairing rule).
