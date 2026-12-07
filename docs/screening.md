# The screen: which names get deep research each day

Stage 37, `atlas.portfolio.screening`. Spec §3.4 ("a cheap quant screen picks around 20–40
names a day for deep LLM research; LLM spend is capped by a budget per day and per run") and
§5 step 5 (the Screener, deterministic).

Deep research on one name (five analysts, the bull/bear/red-team debate, the Research
Director) costs real LLM money. The screen is the deterministic funnel in front of it: it reads
point-in-time data through `DataView` and the thesis registry, scores every candidate, and
returns a `ResearchQueue` that fits the day's research budget. It calls no LLM.

```python
from atlas.portfolio import day_budget_usd, estimate_cost_per_name, screen

cost = estimate_cost_per_name(ledger, config.portfolio.screening.cost)
budget = day_budget_usd(config, ledger, billing_day=utc_today, run_id=run_id)
queue = screen(
    view, registry=registry, holdings=book_symbols, cost=cost, budget_usd=budget, audit=audit_log
)
queue.symbols  # research these, in this order
queue.deferred  # mandatory names the budget could not pay for today
```

## Sources

Each source gives a name a `QueueReason` with a score in [0, 1] and a readable detail.

| Source | Names | Fires when | Score |
|---|---|---|---|
| `thesis_trigger` | holdings | the registry's latest row for the name (as of the day) is a `review` row written by `evaluate_daily`, or the thesis is finished (INVALIDATED, EXPIRED, CLOSED) | 1 |
| `review_due` | holdings | the thesis is ACTIVE, its latest row is its `published` row, and its `review_due` is on or before the day | 1 |
| `rotation` | holdings | see *Rotation* | min(age / C, 1); never researched: 1 |
| `alpha_extreme` | alpha frame | top or bottom `alpha_decile` of the multi-factor `score` (⌊n·decile⌋ names a side; none with fewer than `alpha_min_names` scored) | 2·\|pct − 0.5\| |
| `earnings` | universe + holdings | a known earnings date d calendar days ahead, 0 ≤ d ≤ `earnings_window_days` | 1 − d / (window + 1) |
| `unusual_move` | universe + holdings | the last known session's return minus that session's cross-sectional median, over its own sample std over `move_lookback` sessions: \|z\| > `move_z` | min(\|z\| / `z_full`, 1) |
| `news_spike` | universe + holdings | articles in the last 24 hours (as `news_pit` counts them) against the mean μ of the earlier days: z = (c − μ) / √max(μ, 1) > `news_z` and c ≥ `news_min_articles` | min(z / `z_full`, 1) |

- The registry is read **point in time** (`ThesisRegistry.current(ticker, as_of=day)`: only
  rows whose `event_day` is on or before the day). Stage 36's `evaluate_daily` runs before the
  screen and writes the triggers; the screen reads them instead of re-running the review.
- A name the registry already holds a thesis version of the day for (a resumed run researched
  it), held or not, is dropped from every source.
- The move uses the last session whose bar is known at the decision cutoff, never the decision
  day's own bar. News is counted by `DataView.news_volume` (24-hour buckets before the cutoff,
  roundups and re-published copies dropped).
- A source whose data is missing (`DataError`) is skipped, named in `skipped_sources`, and
  logged; the holdings' sources need only the registry, so mandatory names never depend on the
  data lake. Any other error is raised. When the universe cannot be read, earnings, moves and
  news screen the holdings only, and the audit event records the error (`universe.error`).
- `universe` must name a universe of `config/universe.yaml`: an unknown name is refused when
  the config loads.

## Priority

priority = Σ `weights[source]` × score over a name's reasons (one reason per source, the
strongest). Defaults: `thesis_trigger` 3.0, `review_due` 2.0, `rotation` 1.5,
`alpha_extreme` 1.0, `earnings` 1.0, `unusual_move` 1.0, `news_spike` 0.75. A name is
**mandatory** when one of its sources is in `mandatory` (default: the three holding sources).
Ties go by symbol.

## Selection and the budget rule (collision C1)

The budget pays for `capacity = ⌊budget / cost per name⌋` names.

1. Mandatory names, highest priority first, take up to `capacity` places.
2. Mandatory names that do not fit go to `deferred`. They keep their claim: their sources still
   fire tomorrow, so they come back first. A warning is logged and the audit event says so.
3. Only when no mandatory name is deferred, optional names (by priority) fill the queue up to
   `min(max_names_per_day, capacity)` names in all.

So **the budget is never exceeded** (the `ResearchQueue` contract refuses a queue that costs
more than its budget) and **mandatory names are always included whenever the budget pays for
them**; `max_names_per_day` (25) limits optional names only.

The brief asks for both "mandatory items are always included" and "the budget is never
exceeded". When the mandatory names alone cost more than the day's budget, both cannot hold.
Spec §3.4 (LLM spend capped per day and per run) ranks above the brief, and the Stage 24
gateway raises `BudgetExceeded` past the cap anyway, so queueing beyond it would only make the
research fail half-way. The budget is therefore hard, and the overflow is deferred, not
dropped (`PROGRESS.md › Decisions log`, Stage 37 C1). The owner may change this rule.

## Rotation: every holding at least every C sessions

A holding's age is the number of sessions since its latest thesis version (never researched:
older than any). With H holdings and C = `review_cycle_days` (20), let q = ⌈H / C⌉ and
k = ⌈H / q⌉ (so k ≤ C). Each day the q stalest holdings among those at least max(1, C − k)
sessions old get the `rotation` reason (ties by symbol), and so does every holding at least C
sessions old.

**Claim.** With a steady set of holdings and a budget that pays for the mandatory names, every
holding is researched at least every C sessions, whatever the other sources do.

**Proof.** A holding becomes eligible at age a₀ = max(1, C − k). From then on every holding
ranked ahead of it is at least as old, hence eligible, and none can overtake it (a researched
holding restarts at age 0). At most H − 1 holdings are ahead, and the q stalest eligible are
researched each day, so within ⌈H / q⌉ − 1 = k − 1 more days it is among the q picked: it is
researched at age at most a₀ + k − 1 ≤ C. A holding researched for another reason counts as
researched; a new holding has never been researched and comes first.

The load is spread: about q holdings a day, not all of them every C days. The tests simulate
250 sessions for H ∈ {1, 5, 19, 20, 21, 40, 100} (and C ∈ {1, 7}) against a stream of
higher-priority optional names, and check the longest gap is at most C; with a budget too
small for q names a day the shortfall shows as deferred names and longer gaps, never hidden.

## Cost per name and the day's budget

`estimate_cost_per_name(ledger, cost_config)`:

- mode `fixed`: `default_per_name_usd` (0.06 USD). Backtests should pin this, so a re-run gives
  the same queue (spec §3.3).
- mode `ledger` (default): the Stage 24 ledger has no symbol column, so one researched name is
  one paid first call of the Research Director (`step = round-1`, `attempt = 1`, not a cache
  hit). Runs are taken whole, newest first, until they hold `lookback_names` (50) names; the
  estimate is the paid spend of the nine per-name agents in those runs divided by the names,
  times `margin` (1.25). The macro economist (one per day, not per name) and calls outside any
  run are left out. Fewer than `min_names` (5) names, or a zero average (a fully replayed run),
  gives the default.

`day_budget_usd(config, ledger, billing_day=, run_id=)` is `research_budget_usd` (2.5 of the
5.0 USD daily LLM budget), never above `llm.budgets.daily_usd` or `per_run_usd` (the gateway
refuses spend past them), lowered to what is left of them on the UTC billing day and for the
run when a ledger is given; never below 0.

## Output and audit

`ResearchQueue{as_of, items[{symbol, reasons[], priority, mandatory}], deferred[],
cost_per_name_usd, budget_usd, max_names, skipped_sources[]}` (`atlas.core.types`). With an
`AuditLog`, `screen` records one `SCREENING` event (actor `screener`) whose payload holds the
queue, the cost estimate, the per-source candidate counts, the names researched today and the
universe screened (`{name, names, error}`). The
log line `screening.queue` carries the same counts.

## Settings

`config/fund.yaml › portfolio.screening` (every key commented there): `universe`,
`max_names_per_day`, `review_cycle_days`, `research_budget_usd`, `mandatory`, `weights`,
`alpha_decile`, `alpha_min_names`, `earnings_window_days`, `move_z`, `move_lookback`,
`move_min_obs`, `move_min_names`, `news_z`, `news_lookback_days`, `news_min_articles`,
`z_full`, and `cost` (`mode`, `default_per_name_usd`, `margin`, `lookback_names`, `min_names`,
`agents`, `count_agent`, `first_step`).

## Not here

The fund-day wiring (Stage 55 runs `evaluate_daily`, then the screen with the book's names,
then research on `queue.symbols`) and the backtest's `cost.mode: fixed` pin (Stage 56) are
later stages' work.
