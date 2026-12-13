# Strategy pods and the Fundamental L/S pod

Stage 38 (spec §8 "Pods"). Atlas runs as a multi-manager fund: each **pod** has a mandate, a risk
budget, its own sub-book and a PM, and proposes **views** (and, later, target weights) that the CIO
and the portfolio construction stages combine (Stages 41–43). This page covers the framework
(`atlas.agents.pods`) and the first pod, **Fundamental Long/Short**, whose PM turns the Research
Director's theses ([research-director.md](research-director.md)) into a `PodProposal`.

```python
from atlas.agents.pods import PodContext, build_pods, default_factories

pods = build_pods(cfg, default_factories(gateway, traces=traces, audit=audit))
pod = pods.get("fundamental_ls")
proposal = pod.propose(PodContext(view, run_id=run_id, registry=registry, outlook=outlook))
```

## A pod

`Pod` (`atlas.agents.pods.base`) is built from its id and its `PodConfig` (`config/pods/<id>.yaml`):

- `name`, `mandate`, `risk_budget` (fraction of the fund risk budget), `rebalance` (`daily`,
  `weekly`, `event`) and `universe` (an id from `universe.yaml`);
- `is_due(day, calendar, triggered=...)`: daily pods every session, weekly pods on the first
  session of each ISO week or when an event triggers them, event pods only when triggered;
- `book` / `set_book`: its sub-book, a `PodBook` of signed weights (fractions of NAV: 0.05 = 5%
  long, −0.03 = 3% short) attributed to the pod. `PodBook.from_positions` builds one from
  positions tagged with the pod: the hook Stage 52's accounting fills;
- `pnl()`: the latest `PodPnL` (P&L, high-water mark, drawdown) from its `PodPnLTracker`, which
  takes one NAV-equivalent `Decimal` mark per day. Pod stop rules (−8% / −12%) are Stages 45/49;
- `propose(ctx) -> PodProposal`, and `propose_report(ctx) -> ProposalReport` (the proposal, its
  clips and the pod's details). This is a template method: the subclass's `draft(ctx)`, then the
  mandate, every clip logged (`pod.mandate_clip`), then one `PROPOSAL` audit event when the pod
  has an `AuditLog` (which needs an active run context, checked before drafting).

`PodContext` is everything a pod may use: the point-in-time `DataView` (its only door to data),
the run id, the agent memory, the thesis registry, the day's macro outlook (`outlook_of` accepts a
`MacroOutlook` or a result with `low_quality`, the `OutlookLike` protocol), `trust` (agent →
weight, finite and positive; Stage 54 fills it) and `triggered`. A proposal's id
(`proposal_id_for`) is a digest of the pod id and the day, so a replay writes the same id.

`PodProposal` (`atlas.core.types.portfolio`) carries `views` (ticker, annualised `exp_return`,
`confidence`, `horizon_days`), optional `target_weights`, `exits` (held names to close) and the
`rationale`. A ticker is never both a view and an exit.

## The mandate

`PodMandate` (`pods.<id>.mandate`):

| Key | Meaning |
|---|---|
| `long_allowed` | the pod may hold longs |
| `short_allowed` | the pod may hold shorts (at least one side is allowed) |
| `max_names` | most names in one proposal, views and target weights together |
| `max_gross` | most gross of the target weights, a fraction of fund NAV |
| `min_horizon_days` | view horizons below this get this bound (trading days) |
| `max_horizon_days` | view horizons above this get this bound (trading days) |

`apply_mandate(proposal, mandate, universe=..., book=...)` clips a proposal and returns a
`MandateResult` with one `Clip` (ticker, `MandateRule`, detail) per change. In order:

1. a view or weight on a name outside the pod universe is dropped (`universe`);
2. a view or weight on a side the mandate does not allow is dropped (`side`);
3. a horizon outside the band is set to the nearest bound, its annual return unchanged (`horizon`);
4. names beyond `max_names` are dropped, views with the lowest confidence first, then the
   smallest weights (`max_names`);
5. target weights over `max_gross` are scaled down together (`max_gross`);
6. an exit of a name the pod does not hold is dropped (`not_held`);
7. every held name left with no view, no weight and no exit is added to the exits
   (`exit_added`): a proposal always states the whole book it wants.

Pods report their own rules' clips the same way, as `pod_rule` (for the Fundamental L/S pod: a
name the PM chose to open that found no slot; `POD_RULE` in code).

`mandate_violations(...)` is the checker: an empty tuple means the proposal satisfies the
mandate. "Proposals always satisfy the mandate" is tested as a hypothesis property (random
proposals and books, `test_pod_mandate.py`) and asserted on every pod proposal in the tests.

Only the Fundamental L/S pod sets a real mandate in Stage 38 (30 names, gross 0.60, horizons
21–126 sessions: spec §8's 1–6 months). The other pod files carry the permissive defaults until
Stages 39–40 set theirs. `max_gross` binds target weights only; view pods' gross is enforced
when the views are sized (Stages 41–43).

## The registry

`build_pods(config, factories)` makes one pod per enabled pod id of `config/pods/*.yaml` that has
a factory, in the config's order (the files' names), and returns a `PodRegistry` (`pods`,
`get(id)`, `disabled`, `unimplemented`). A `PodFactory` is called with the pod id, its
`PodConfig` and the whole `AtlasConfig`. An enabled pod with no factory yet (systematic, stat-arb,
global macro, event-driven until Stages 39–40) is listed in `unimplemented` and logged, not an
error. `default_factories(gateway, **agent_kwargs)` holds the built pods' factories (today
`fundamental_ls_factory`). Risk budgets of all pods sum to 1.0 (config validation).

## The Fundamental L/S pod

`FundamentalLSPod` (`atlas.agents.pods.fundamental_ls`) reads the thesis registry point in time
and decides in three steps. Code decides every number and every rule; the PM model only chooses
among what code allows.

**1. The slate.** Each held name is checked in order: outside the universe, held on a side the
mandate does not allow, no thesis, a thesis that is not ACTIVE (INVALIDATED, EXPIRED, CLOSED), a
FLAT thesis, a return that cannot be annualised: each is a **forced exit** the PM cannot
overrule. A held name whose ACTIVE thesis points the way it is held is a **hold**. A flip (the
thesis now points the other way) is a candidate in the new direction, and exits when it does not
open. Each ACTIVE non-FLAT thesis on a name not held is a **candidate** if it is in the universe,
on an allowed side, at least `min_conviction_open` and at most `max_open_age_days` sessions old;
otherwise it is **ineligible** with the reason (a FLAT thesis: "thesis is FLAT").

**2. The PM** (`FundamentalPM`, deep tier, no tools, prompt `pod_fundamental_ls.j2`) sees the
candidates and holds with their theses (the Director's note, return quantiles, kill criteria), the
book, the pod's P&L and drawdown, the macro outlook's sector tilts (withheld when the outlook is
`low_quality`) and its lessons, and answers a `PMDraft`: one `PMDecision` per listed name
(`PMAction` OPEN or SKIP for a candidate, HOLD or EXIT for a hold), each citing its own thesis
id (`thesis:<id>:v<version>`), and a rationale. `pm_problems` checks the answer (a name not
listed, a missing or repeated name, the wrong kind of action, a missing citation, an over-long
rationale): one repair turn, then `low_quality`. With nothing to decide the model is not called.

**3. The decision** (`decide`): forced exits always stand; a hold the PM marks EXIT exits (also on
a `low_quality` answer: exits add no risk); OPENs count only on an `ok` answer, within the slots
`max_names` leaves after the kept holds. When the slots bind and `pair_within_sector` is on,
same-sector long/short pairs and single names that hedge a hold of the other side in their sector
go first, ranked by their weaker confidence, then the strongest single names; the left-out names
are `pod_rule` clips. The sectors are the reference GICS sectors, which are today's, not point in
time ([data-limitations.md](data-limitations.md) item 7): pairing before a reclassification uses the
later sector. A failed run (an `LLMError`, a spent budget included) opens nothing, keeps
the holds and the forced exits, and is logged. The report's details carry the PM status (`ok`,
`low_quality`, `failed`, `skipped`), the error, the trust used, the forced exits, the candidates
and the ineligible names.

Each view comes from its thesis:

- `exp_return` = `(1 + p50) ** (sessions_per_year / horizon_days) - 1`, the thesis' simple return
  over its horizon annualised (`quant.features.sessions_per_year`, 252);
- `confidence` = `min(1, conviction × trust)`, where trust is that of the thesis' author,
  `research_director` (`default_trust` when none is known);
- `horizon_days` = the thesis horizon (the mandate clips it to 21–126).

`PodPMConfig` (`pods.fundamental_ls.pm`):

| Key | Meaning |
|---|---|
| `min_conviction_open` | least thesis conviction (before trust) to open a position |
| `max_open_age_days` | a thesis older than this many sessions does not open |
| `pair_within_sector` | when slots are short, same-sector long/short pairs go first |
| `default_trust` | trust of the thesis author when none is known, in (0, 2] |
| `memory_k` | lessons and own episodes the PM recalls (0: none) |
| `rationale_max_chars` | the longest rationale kept |

## The open threshold

The brief named 0.55. It was calibrated before use (brief note 1, plan D11): a rule written down
before the sample was read (keep 0.55 if 20–80% of the non-FLAT theses reach it, otherwise the
median non-FLAT conviction on a 0.05 grid), on a pre-registered live sample of 18 theses for
2026-11-24. Two of 11 non-FLAT theses reached 0.55, so the threshold is the median, **0.40**,
applied to the thesis conviction before trust. It lives in `config/pods/fundamental_ls.yaml` and
was never tuned on returns or the hold-out; one sample on one date is evidence, not a guarantee,
and Stage 54's calibration refines it. With 0.40 the recorded Stage 36 theses give: AAPL LONG 0.55
and XOM LONG 0.45 open, JPM FLAT 0.25 does not.

## Testing

- `tests/unit/agents/pods/`: the contract, the config, the pod base, the mandate (with the
  hypothesis property), the registry, the slate and decision rules, the PM agent and the pod, all
  on a FakeLLM and a small pod-world lake read through a real `DataView`;
- `tests/unit/agents/pods/test_fundamental_scenarios.py`: synthetic SHORT and FLAT theses through
  the whole pod (a SHORT at, above and below the threshold; INVALIDATED, EXPIRED and CLOSED
  held theses; a FLAT thesis, held and not; same-sector pairs when slots bind), every proposal
  checked with `mandate_violations`;
- `tests/integration/test_fundamental_pod_fixture.py` (`integration`): the three recorded Stage 36
  theses with the Director's notes and entry prices, on a lake merged from the three bundles'
  recorded slices, the pod built from the shipped config through the registry, and a PM that
  opens every candidate it is shown. No main lake, key or provider call.

## Left to later stages

- Stages 39–40 set their pods' mandates and build their factories.
- Stage 41 scales each pod's views by the trust of the *pod* (not the Director's again), and
  clips |μ| (a thesis with a short horizon annualises to a large return).
- Stages 41–43 size the views and enforce view pods' gross.
- Stages 45/49 add pod stop rules; Stage 52 fills the books and the P&L marks; Stage 53 scores
  the predictions; Stage 55 runs the pods in the fund graph.
