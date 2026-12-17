# Strategy pods: the framework and the five pods

Stage 38 (spec §8 "Pods"). Atlas runs as a multi-manager fund: each **pod** has a mandate, a risk
budget, its own sub-book and a PM, and proposes **views** (and, later, target weights) that the CIO
and the portfolio construction stages combine (Stages 41–43). This page covers the framework
(`atlas.agents.pods`) and the first pod, **Fundamental Long/Short**, whose PM turns the Research
Director's theses ([research-director.md](research-director.md)) into a `PodProposal`, and
(Stage 39) the two deterministic quant pods: **Systematic Factor**, the Stage 22 multi-factor
alpha as views, and **Stat-Arb**, the Stage 23 pairs engine as dollar-neutral target weights.
Neither quant pod calls a model. Stage 40 adds the last two discretionary pods: **Global Macro**
(views on ETFs from the macro outlook and the trend) and **Event-Driven** (earnings trades as
target weights, each with a dated hard exit).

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
| `max_weight` | the largest \|target weight\| of one name, a fraction of fund NAV (Stage 40; `null` = no per-name cap) |

`apply_mandate(proposal, mandate, universe=..., book=...)` clips a proposal and returns a
`MandateResult` with one `Clip` (ticker, `MandateRule`, detail) per change. In order:

1. a view or weight on a name outside the pod universe is dropped (`universe`);
2. a view or weight on a side the mandate does not allow is dropped (`side`);
3. a horizon outside the band is set to the nearest bound, its annual return unchanged (`horizon`);
   a target weight beyond `±max_weight` is set to the bound (`max_weight`; Stage 40);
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

Every pod file sets its mandate: Fundamental L/S in Stage 38 (30 names, gross 0.60, horizons
21–126 sessions: spec §8's 1–6 months), Systematic and Stat-Arb in Stage 39, Global Macro and
Event-Driven in Stage 40 (below). `max_gross` binds target weights only; view pods' gross is
enforced when the views are sized (Stages 41–43).

## The registry

`build_pods(config, factories)` makes one pod per enabled pod id of `config/pods/*.yaml` that has
a factory, in the config's order (the files' names), and returns a `PodRegistry` (`pods`,
`get(id)`, `disabled`, `unimplemented`). A `PodFactory` is called with the pod id, its
`PodConfig` and the whole `AtlasConfig`. An enabled pod with no factory is listed in
`unimplemented` and logged, not an error; since Stage 40 the shipped config leaves none.
`default_factories(gateway, *, light=None, shortability=None, **agent_kwargs)` holds the five
pods' factories: `fundamental_ls_factory`, `global_macro_factory` and `event_driven_factory`
(their PMs on the gateway, with `agent_kwargs`), and `systematic_factory()` and
`statarb_factory()`, which need no gateway and get the same `audit`. The Event-Driven pod also
gets the research path `light` (a `LightResearchGraph`; without one it lists no pre-event name)
and the borrow check `shortability`. They start from a fresh state (no IC seed, an empty signal
journal, no pair or event book); to continue a saved state, build the factory with it:
`systematic_factory(ic_seed=..., journal=...)`, `statarb_factory(pair_book=...)`, or
`EventDrivenPod.set_event_book(...)`.
Risk budgets of all pods sum to 1.0 (config validation).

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

## The Systematic Factor pod

`SystematicFactorPod` (`atlas.agents.pods.systematic`, `config/pods/systematic.yaml`, weekly,
risk budget 25%) turns the Stage 22 multi-factor alpha (`quant.alpha.multifactor`: the
sector-neutral composite of the cleaned factor z-scores, today quality 0.62 and reversal 0.38)
into views. Each decision:

1. scores the universe point in time (Stage 22 `component_frame` and `MultiFactorModel`), with
   the trailing IC from the signal journal (below) and an optional seed;
2. picks the book with `select_book` (a `Selection`: longs, shorts, kept, entered, exits with
   their reasons, per-sector quotas and counts);
3. proposes one view per selected name and one exit per held name not selected, then records
   the day's cross-section in the journal.

**Rules, in plain words.**

- **Sides by sector** (`sector_balanced`). `n_long` names long (the top of the composite) and
  `n_short` short (the bottom). Each GICS sector gets long and short slots in proportion to its
  scored names (`sector_quotas`, largest remainder, at most half a sector's names per side), so
  with `n_long = n_short` each sector carries as many longs as shorts. Names without a sector
  form their own group. Net sector exposure in weights is the optimiser's job (Stage 42).
- **No edge, no view.** A name can only be held on the side of its expected return, which must
  be non-zero, with positive confidence. When the trailing IC is at or below 0 the Grinold IC is
  floored at 0: every expected return is 0, nothing is selectable, every held name exits and the
  report says `signal: off`.
- **Hold band** (`hold_band`, default 0.5). A held name stays while it can still be held on its
  side and its rank in its sector is within `quota + ceil(hold_band x quota)`: enter in the top
  40, leave beyond about 60. New names fill the slots left, best first. This is the "do not
  trade if the rank change is small" rule; the smoke run measures the turnover it saves.
- **Exits** carry their `ExitReason`: `not_scored` (no alpha today: no data, too few names, not
  a member), `no_edge` (expected return zero or on the other side, or no confidence),
  `out_of_band` (ranked beyond quota plus buffer), `trimmed` (inside the band, but the side
  already holds more kept names than its total: the ones furthest past their quota go first).
- **Views.** `exp_return` is the Grinold annualised expected **residual** (sector-relative)
  return, not a total return; `confidence` = coverage x reliability; `horizon_days` = the model
  horizon (21, inside the mandate's 21–63). Stage 41 places these views knowing they are
  residual (Backlog).
- **Settings are fixed for a state.** The pod refuses a view whose alpha or factor settings
  differ from the ones it was built with, and a universe other than the model's (`ConfigError`).

The mandate: long and short, `max_names` 80 (40 + 40), `max_gross` 0.50 (25% budget x 200% fund
gross), horizons 21–63. `diagnostics()` returns the latest draft's signal statistics: whether
the signal is on, names scored, the IC used and where it came from (`history`: the journal and seed
ICs, or the `prior`), its reliability, mean, t-stat and observations (from the journal and
the seed), the component weights, quotas, counts, kept,
entered, exits and the names traded.

## The signal journal

Nothing in the lake stores the composite's IC, so the pod keeps its own: a `SignalJournal` of the
cross-sections it scored (each day's cleaned component z-scores and composite). At a later
decision `journal_ic_history` measures the Spearman IC of each recorded day with its label, the
compounded simple return over the next 21 sessions read through the view, only for the days
whose label is already known (the label's end is before the decision day). So the confidence is
point in time; the day's own entry never feeds its own draft, and a re-draft of the same day
gives the same proposal and journal.

A new pod has no history, so its confidence starts from the Stage 22 prior (`ic_prior` 0.03,
`prior_confidence` 0.5) until `ic_min_obs` (12) ICs are known. An `ic_seed` (an IC history, e.g.
a Stage 22 research run's `ic_history_h21.csv`) fills the time before the journal's first
entry (`merge_ic`); from that day the journal alone covers the period, so the same returns are
never counted twice. A seed from a research run is in-sample for the years it covers. The journal
keeps `ic_window_months` plus the label horizon, carries a fingerprint of the alpha and factor
settings, refuses to mix with another fingerprint, and serialises (`to_dict` / `from_dict`) for
the orchestration to save (Stage 55).

## The Stat-Arb pod

`StatArbPod` (`atlas.agents.pods.statarb`, `config/pods/statarb.yaml`, daily, risk budget 15%)
runs the Stage 23 pairs engine (`quant.statarb`) live and proposes **target weights only**, no
views. Each open pair holds the pod's `pair_gross` (default 0.0075 of NAV = `max_gross` 0.30 /
`max_pairs` 40): `+pair_gross/2` on the long leg and `-pair_gross/2` on the short leg, summed over
pairs, so every pair is dollar-neutral. Held names without a weight are exits.

**Rules, in plain words.** Pairs are formed on the first session of each month from the last
504 sessions (correlation, Engle-Granger p-value, half-life and Hurst screens, at most 40 pairs
and 2 per name). A pair enters when its spread's z-score passes ±2, exits inside ±0.5, and
closes on a stop loss beyond ±4, a breakdown (the p-value re-tested every 5 sessions rises above
0.2), a time stop (3 x the half-life) or when it is not reselected. Two pod rules join them: a
pair closes, both legs at once, when a leg leaves the universe or has no data in the z window;
it then stays locked until the next formation. Every close is reported with its event
(`PairEvent`, `PairEventKind`): `enter_long`, `enter_short`, `exit`, `stop_loss`, `breakdown`,
`time_stop`, `deselected`, `left_universe`, `no_data`.

The mandate: long and short, `max_names` 80 (2 legs x 40 pairs), `max_gross` 0.30 (15% budget x
200%), horizons 1–63 (unused: no views). The pod refuses a mandate under which the validator
could drop one leg of a pair (one side not allowed, `max_names < 2 x max_pairs`, or
`pair_gross x max_pairs > max_gross`), so the mandate never breaks pair neutrality.
`diagnostics()` returns every open pair's legs, weights, state, z-score, expected return,
confidence, p-value, hedge ratio and half-life, the day's events, the formation and how many
sessions were replayed.

## The pair book

Stage 23's state machine depends on the path (entries, stops, locks, parameters kept while a
pair is open, breakdown re-tests counted from the formation). The pod keeps that state as a
`PairBook`: frozen, serialisable, one `LivePair` per selected pair (its parameters, state,
p-value and the parameters waiting for a flat moment). `advance` moves the book one session,
from the closes before that session only; `replay` moves it over several. A draft replays the
missed sessions from one read of the view; a pod with no book, or one older than `warmup_months`
(default 10, more than the 180-session time stop), cold-starts from the first session of the
month `warmup_months` back. A re-draft of the same day starts again from the book before it.
The book carries a fingerprint of `quant.statarb` and refuses other settings.

The engine is proved equal to the Stage 23 backtest: over the same window a replay gives
`pairs_backtest`'s open pairs, events and target weights session by session (scaled by
`pair_gross / quant.statarb.pair_gross`) (`test_statarb_engine.py`). The Stage 23 Backlog items
for this strategy (a thin edge after costs, beta-neutral legs, cost-aware entry, keeping open
pairs through reselection) are strategy changes left to Stage 58, to be tested walk-forward.

## The Global Macro pod

`GlobalMacroPod` (`atlas.agents.pods.global_macro`, `config/pods/global_macro.yaml`, weekly,
risk budget 20%) proposes **views** on the ETFs of the `macro_etfs` universe. Code decides every
number; its PM (`GlobalMacroPM`, deep tier, prompt `pod_global_macro.j2`) only answers, per ETF,
`LONG`, `SHORT` or `NONE` (`MacroAction`) with a conviction in [0, 1] and a hedge flag: a
`MacroDraft` of one `MacroDecision` per listed ETF (each citing its trend item) and a rationale.
It names no return and no size.

**The slate** (`build_macro_slate`). Every ETF of the universe on the day, with its Stage 22
TSMOM trend (the blend `b` in [-1, 1], four lookbacks voting), its annualised vol, the macro
economist's view on it (only from a `MacroOutlook` that passed its checks; a `low_quality`
outlook's views are withheld), whether it is held and, for a listed hedge, its correlation to
the fund benchmark. The regime comes from `PodContext.regime` or is computed (`regime_at`); a
`DataError` shows "regime unavailable". An ETF without a vol cannot be sized: it is listed as
ineligible, and a held one exits.

**Views by code** (`macro_view`). `exp_return = side x sharpe_prior x vol x conviction`
(annualised; the TSMOM prior, so a full-conviction view equals a unanimous trend);
`confidence = conviction x trust` (the PM's trust, `default_trust` when none is known, capped
at 1); `horizon_days = view_horizon_days`. `NONE`, or a side at conviction 0, on a held ETF
exits it.

**Fail safe.** When the PM fails (`LLMError`) or its answer stays `low_quality`, nothing new
opens; a held ETF keeps a view only where its trend points the way it is held (the trend's own
numbers), else it exits; the exits of a `low_quality` answer (`NONE` or conviction 0) still
count. The pod never guesses.

| Key (`pods.global_macro.global_macro`) | Meaning |
|---|---|
| `strong_trend` | the \|b\| from which a trend is strong (0.5: three of four lookbacks agree net) |
| `against_trend_min_conviction` | the least conviction of a view against a strong trend (0.7) |
| `view_horizon_days` | the horizon of every view, trading days (63) |
| `hedges` | the ETFs the PM may flag as hedges (TLT, GLD, UUP; each in the universe) |
| `hedge_corr_window` | sessions of daily returns for a hedge's correlation (126) |
| `hedge_max_corr` | a hedge flag stands only while that correlation is at most this (0.0) |
| `default_trust` | the PM's trust when none is known (1.0) |
| `memory_k` | lessons and own episodes the PM recalls |
| `rationale_max_chars` | the longest rationale kept |

The mandate: long and short, `max_names` 30, `max_gross` 0.40 (20% budget x 200% fund gross),
horizons 21–126 sessions (weeks to months).

## The trend-conflict rule

A view whose side is against the ETF's trend when the trend is strong (`|b| >= strong_trend`)
needs a conviction of at least `against_trend_min_conviction` (0.7). Code enforces it after the
PM (`against_strong_trend`, `decide_macro`): a view that breaks it is dropped with a `pod_rule`
clip, and a held ETF then exits. An ETF with no trend row counts as no strong trend. The prompt
states the rule, but the code is what holds it (`test_global_macro_pod.py`: a 0.6 view against
a strong trend is dropped, a 0.75 view is kept).

## Hedges

The PM may flag a listed hedge. Code computes each hedge's correlation of daily returns with
`fund.benchmark` (SPY) over `hedge_corr_window` sessions (`hedge_correlations`; fewer than 80%
of the window's sessions with both returns = unknown). The flag stands only while that
correlation is at most `hedge_max_corr`: a "hedge" that moves with equities is not one. The
proposal's rationale and details carry the note ("hedge TLT: 126-session correlation to SPY
-0.31"). A hedge view obeys every other rule, the trend-conflict rule included.

## The Event-Driven pod

`EventDrivenPod` (`atlas.agents.pods.event_driven`, `config/pods/event_driven.yaml`,
`rebalance: event`, risk budget 10%) trades around earnings and sends **target weights**, no
views: the brief sizes its trades itself (at most 1.5% of NAV each, a dated hard exit), which a
view could not state. Its PM (`EventPM`, deep tier, prompt `pod_event_driven.j2`) only judges:
`OPEN` or `SKIP` with a side (`LONG`, `SHORT`) and a conviction for each candidate, `HOLD` or
`EXIT` for each live trade (`EventAction`, `EventSide`): an `EventDraft` of one `EventDecision`
per listed name and a rationale. Trades are of two kinds (`TradeKind`): `pre` and `post`.

**Pre-event names.** Members whose earnings reaction is 1 to `pre_event_sessions` sessions
ahead, not yet decided for that event, ranked by the mean |CAR| of their last
`reaction_history` reactions, at most `max_pre_event_names`. Each is researched by the
**lightweight research path** (`atlas.orchestration.light_research`, `LightResearchGraph`): the
news, quant and technical analysts in parallel, quick tier, no debate and no Director. A name
whose research failed is never opened.

**Post-event names.** Members whose latest reaction gives a live PEAD signal (Stage 22) with
confidence at least `min_pead_confidence`, ranked by that confidence, at most
`max_post_event_names`; the PM reads the reaction and the latest news. A drift trade's side is
the PEAD direction (an answer against it is refused).

**Sizing.** `w = side x pre_event_max_weight x conviction` (pre) or
`side x post_event_max_weight x conviction` (post); an open needs a conviction of at least
`min_conviction_open`. The mandate's `max_weight` (0.015, 1.5%) clips anything above it, a
second line. The pod opens only while the book stays inside `max_names` and `max_gross`, so the
mandate never trims a trade the event book holds.

**Earnings dates.** An event before the open (`BMO`) reacts on its date, one after the close
(`AMC`) at the next session, an `unknown` time on either. An `estimated` date (Stage 12: the last
report plus 52 weeks) gets `estimate_margin_sessions` either way.

**Fail safe.** A PM that fails opens nothing and decides nothing (the events stay open for the
next decision); live trades run to their hard exits, and `EXIT` answers count. An integrity
error in the research (`LookAheadError`, `CacheMiss`) raises `OrchestrationError`.

**Cadence.** `triggers(view)` names why a decision is due: a hard exit today or overdue,
pre-event names, fresh reactions. It reads data only, never calls a model and never changes
the pod; the orchestration asks it every session (Stage 55).

| Key (`pods.event_driven.event_driven`) | Meaning |
|---|---|
| `pre_event_sessions` | a name is pre-event when its reaction is 1 to this many sessions ahead (10) |
| `post_event_sessions` | a drift trade never lives past this many sessions after the reaction (60) |
| `drift_horizon_sessions` | a drift trade's hard exit, sessions after entry (21) |
| `pre_event_max_weight` | pre-event size at full conviction (0.005) |
| `post_event_max_weight` | drift size at full conviction (0.015; at most the mandate `max_weight`) |
| `min_conviction_open` | the least conviction to open (0.5) |
| `min_pead_confidence` | the least PEAD confidence of a post-event name (0.2) |
| `max_pre_event_names` | most pre-event names researched and decided per decision (8) |
| `max_post_event_names` | most post-event names decided per decision (8) |
| `reaction_history` | past reactions whose mean \|CAR\| ranks the pre-event names (4) |
| `estimate_margin_sessions` | the margin around an estimated earnings date (3) |
| `news_lookback_days` | calendar days of news the PM reads (7) |
| `news_limit` | most news items per name (10) |
| `memory_k` | lessons and own episodes the PM recalls |
| `rationale_max_chars` | the longest rationale kept |

The mandate: long and short, `max_names` 40, `max_gross` 0.20 (10% budget x 200%),
`max_weight` 0.015, horizons 1–63 (unused: no views).

## Hard exits

Every trade opens with a dated hard exit `exit_by` (the trade closes at the decision of that
session, filled at its close):

- a pre-event long, or a short whose borrow is confirmed: the latest plausible reaction session
  (it holds through the announcement);
- a pre-event short whose borrow is not confirmed: the session before the earliest plausible
  reaction. **No short is held through earnings while shortability is uncertain**; the borrow
  check `shortability` (symbol -> confirmed?) says "not confirmed" until a borrow source exists
  (Stage 60), and a name with `is_shortable` false is never shorted;
- a drift trade: `drift_horizon_sessions` after entry, never later than `post_event_sessions`
  after the reaction window; a drift short without confirmed borrow also exits before its next
  earnings reaction.

A trade at or past its `exit_by` exits at that decision whatever the PM says (`forced_exits`),
skipped days included; so does a trade on a name that left the universe. The PM may exit earlier.
`test_event_exits_trigger_at_horizon` opens one trade of each kind and advances the pod session
by session: each is held before its `exit_by` and gone at it.

## The event book

`EventBook` holds the live trades (`EventTrade`: symbol, kind, side, weight, entry, `exit_by`,
borrow) and the decided events, frozen and serialisable (`to_dict` / `from_dict`), with a
fingerprint of the pod settings and `quant.alpha.pead` (another fingerprint is refused). A
decision on day D starts from the book of the last day before D; a re-draft of D starts again
from that book; a day before the book's day is refused, and so is the day of a restored book
(the book before that day is not known: the next decision is on a later day). Each event is
decided once, so the PM
is never asked twice about the same earnings. `event_book` / `set_event_book` read and restore
it (the orchestration saves it, Stages 55/56).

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
  opens every candidate it is shown. No main lake, key or provider call;
- Stage 39: `test_systematic_rules.py` (quotas, hold band, exits), `test_systematic_journal.py`
  (point-in-time IC, fingerprints, serialisation), `test_systematic_pod.py`,
  `test_statarb_engine.py` (the pair book against `pairs_backtest`, session by session) and
  `test_statarb_pod.py` (warm and cold starts, pod rules, dollar neutrality on every session of a
  daily run, mandate refusals), on small synthetic lakes; the real-lake smoke run of both pods is
  in-sample (2020–2021) and recorded in the stage's artifacts, not a test;
- Stage 40: `test_global_macro_rules.py`, `test_global_macro_pm.py` and
  `test_global_macro_pod.py` (an ETF world with planted trends and hedges: the trend-conflict
  rule end to end, hedge notes, fail safe), `test_event_rules.py`, `test_event_pm.py` and
  `test_event_pod.py` (an earnings world with scheduled, estimated and actual events, reactions
  and news, the real light research graph on fake analysts: the hard exits session by session,
  no short through earnings, `triggers`), every proposal checked with `mandate_violations`; the
  real-lake smoke run is in-sample and recorded in the stage's artifacts.

## Left to later stages

- Stage 60 gives the Event-Driven pod a borrow source (Alpaca's `easy_to_borrow` / `shortable`
  flags) for its `shortability` check.
- Stage 41 (done) places the Systematic pod's views as residual (sector-relative) returns
  ([black-litterman.md](black-litterman.md)).
- Stage 55/56 save and restore the pods' state (the signal journal, the pair book, the event
  book) and run the Event-Driven pod's `triggers` every session.
- Stage 41 (done) scales each pod's views by the trust of the *pod* (not the Director's again),
  and clips |μ| (a thesis with a short horizon annualises to a large return); see
  [black-litterman.md](black-litterman.md). Defining the pod-level trust is Stage 54's.
- Stages 42–43 size the views and enforce view pods' gross.
- Stages 45/49 add pod stop rules; Stage 52 fills the books and the P&L marks; Stage 53 scores
  the predictions; Stage 55 runs the pods in the fund graph.
