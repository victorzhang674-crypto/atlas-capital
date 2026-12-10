"""The screen (Stage 37, spec §3.4 and §5 step 5): which names get deep LLM research today,
within the day's research budget. Deterministic: the same inputs give the same queue.

**Sources** (`ScreenSource`), each giving a name a `QueueReason` with a score in [0, 1]:

- `thesis_trigger` (holdings): the thesis registry shows that a trigger fired, read point in
  time (rows whose day is at most the view's day): the latest row is a `review` row written by
  `evaluate_daily` (earnings, a move beyond its sigmas, an unknown criterion), or the thesis is
  finished (INVALIDATED, EXPIRED, CLOSED). Score 1. `evaluate_daily` runs before the screen.
- `review_due` (holdings): an ACTIVE thesis whose latest row is its `published` row and whose
  scheduled `review_due` is on or before the day. Score 1.
- `rotation` (holdings): see **Rotation**. Score min(age / C, 1); never researched: 1.
- `alpha_extreme`: the top and bottom `alpha_decile` of an alpha frame's `score` (the
  multi-factor model by default): ⌊n x decile⌋ names on each side, none with fewer than
  `alpha_min_names` names scored. Score 2 |pct - 0.5| with pct = (rank - 0.5) / n.
- `earnings`: a known earnings date (scheduled or estimated) d calendar days after the view's
  day, 0 <= d <= `earnings_window_days`. Score 1 - d / (window + 1).
- `unusual_move`: the last known session's return minus the cross-sectional median return of
  that session (the market's move; the raw return when fewer than `move_min_names` names have
  one), over the sample std of that residual over the `move_lookback` sessions before it (at
  least `move_min_obs` of them): |z| > `move_z`. Score min(|z| / `z_full`, 1).
- `news_spike`: the articles of the last 24 hours before the cutoff (`DataView.news_volume`)
  against the mean μ of the `news_lookback_days - 1` days before: z = (c - μ) / sqrt(max(μ, 1))
  (Poisson scale) > `news_z` and c >= `news_min_articles`. Score min(z / `z_full`, 1).

A name researched today already (the registry holds a thesis version of the day: a resumed
run), held or not, is left out of every source. A source whose data is missing (`DataError`)
is skipped and named in the queue's `skipped_sources`; the holdings' sources need only the
registry. When the universe cannot be read, the other sources screen the holdings only and the
audit event records why (`universe.error`).

**Priority** = Σ `weights[source]` x score over a name's reasons. A name is **mandatory** when
one of its sources is in `mandatory` (by default the three holding sources).

**Selection** (plan D4 and C1): the budget pays for `capacity` = ⌊budget / cost⌋ names.
Mandatory names, highest priority first, take up to `capacity` places; the rest are `deferred`
(they keep their claim: their sources still fire tomorrow). Optional names, highest priority
first, fill the queue up to `min(max_names_per_day, capacity)` names, and only when no
mandatory name is deferred. Ties go by symbol. So the queue never costs more than the budget,
and mandatory names are all queued whenever the budget pays for them; `max_names_per_day`
limits optional names only.

**Rotation** (plan D6). A holding's age is the number of sessions since its last research
(the day of its latest thesis version; never researched: older than any). With H holdings and
C = `review_cycle_days`, let q = ⌈H / C⌉ and k = ⌈H / q⌉ (so k <= C). Each day the q stalest
holdings among those at least max(1, C - k) sessions old get the `rotation` reason (ties by
symbol), and so does every holding at least C sessions old. Claim: with a steady set of
holdings and a budget that pays for the mandatory names, every holding is researched at least
every C sessions. Proof: a holding becomes eligible at age a0 = max(1, C - k). From then on
every holding ranked ahead of it is older, hence eligible, and none can overtake it (a holding
researched restarts at age 0); at most H - 1 are ahead and q of the eligible stalest are
researched each day, so within ⌈H / q⌉ - 1 = k - 1 more days it is among the q picked: it is
researched at age at most a0 + k - 1 <= C. A holding researched for any other reason counts
as researched. A new holding has never been researched and comes first.

**Cost** (plan D5, R3): `estimate_cost_per_name` averages the paid cost of one name's deep
research (the five analysts, the debaters and the Director, `cost.agents`) in the Stage 24
ledger over the newest whole runs holding `cost.lookback_names` names, a name being one paid
first call of the Director (`cost.count_agent`, step `cost.first_step`, attempt 1), times
`cost.margin`. Mode `fixed` (backtests: the same queue on every re-run, spec §3.3) uses
`cost.default_per_name_usd`, as does `ledger` mode with fewer than `cost.min_names` names.
`day_budget_usd` is `research_budget_usd`, never above the LLM budgets of the day and of a
run, lowered to what is left of them when a ledger is given. Units: USD.
"""

import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final, Literal

import numpy as np
import pandas as pd

from atlas.agents.thesis.registry import FINISHED, ThesisRegistry
from atlas.core.audit import AuditLog, EventType
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, ScreeningConfig, ScreeningCostConfig
from atlas.core.errors import DataError
from atlas.core.logging import get_logger
from atlas.core.types import QueueItem, QueueReason, ResearchQueue, ScreenSource
from atlas.data.view import DataView
from atlas.llm.cost import CostLedger, UsageRecord
from atlas.quant.alpha import AlphaModel, MultiFactorModel, check_alpha_frame

_log = get_logger(__name__)

AUDIT_ACTOR: Final = "screener"
"""The actor of the screen's audit event."""

_SOURCE_ORDER: Final = {s: n for n, s in enumerate(ScreenSource)}
_COST_SLACK: Final = 1e-9
"""USD of float slack in the capacity rule (the queue contract allows the same)."""


# --- priority and selection -----------------------------------------------------------------


def source_weights(config: ScreeningConfig) -> dict[ScreenSource, float]:
    """The config's `weights`, keyed by `ScreenSource`."""
    return {ScreenSource(k): float(v) for k, v in config.weights.items()}


def priority(reasons: Iterable[QueueReason], weights: Mapping[ScreenSource, float]) -> float:
    """The weighted sum Σ weights[source] x score of `reasons`."""
    return math.fsum(weights[r.source] * r.score for r in reasons)


def capacity(budget_usd: float, cost_per_name_usd: float) -> int:
    """The most names whose research at `cost_per_name_usd` each fits in `budget_usd`."""
    if cost_per_name_usd <= 0 or not math.isfinite(cost_per_name_usd):
        raise ValueError(f"cost per name must be positive and finite, got {cost_per_name_usd}")
    if budget_usd <= 0:
        return 0
    n = math.floor(budget_usd / cost_per_name_usd)
    while (n + 1) * cost_per_name_usd <= budget_usd + _COST_SLACK:
        n += 1
    while n > 0 and n * cost_per_name_usd > budget_usd + _COST_SLACK:
        n -= 1
    return n


def merge_reasons(
    found: Iterable[tuple[str, QueueReason]],
) -> dict[str, tuple[QueueReason, ...]]:
    """One reason per source per symbol (the highest score when a source names a symbol twice),
    in `ScreenSource` order; symbols sorted."""
    best: dict[str, dict[ScreenSource, QueueReason]] = {}
    for symbol, r in found:
        held = best.setdefault(symbol, {})
        if r.source not in held or r.score > held[r.source].score:
            held[r.source] = r
    return {
        s: tuple(sorted(best[s].values(), key=lambda r: _SOURCE_ORDER[r.source]))
        for s in sorted(best)
    }


def select_queue(
    candidates: Mapping[str, Sequence[QueueReason]],
    *,
    as_of: date,
    config: ScreeningConfig,
    cost_per_name_usd: float,
    budget_usd: float,
    skipped_sources: Sequence[ScreenSource] = (),
) -> ResearchQueue:
    """The research queue of `candidates` (symbol -> reasons) under the module's selection
    rule (module docstring, **Selection**): `cost_per_name_usd` and `budget_usd` in USD."""
    weights = source_weights(config)
    mandatory_sources = set(config.mandatory)
    items = [
        QueueItem(
            symbol=symbol,
            reasons=tuple(reasons),
            priority=priority(reasons, weights),
            mandatory=any(r.source in mandatory_sources for r in reasons),
        )
        for symbol, reasons in candidates.items()
    ]
    items.sort(key=lambda i: (-i.priority, i.symbol))
    must = [i for i in items if i.mandatory]
    may = [i for i in items if not i.mandatory]
    room = capacity(budget_usd, cost_per_name_usd)
    queued, deferred = must[:room], must[room:]
    if not deferred:
        free = max(min(config.max_names_per_day, room) - len(queued), 0)
        queued += may[:free]
    return ResearchQueue(
        as_of=as_of,
        items=tuple(queued),
        deferred=tuple(deferred),
        cost_per_name_usd=cost_per_name_usd,
        budget_usd=budget_usd,
        max_names=config.max_names_per_day,
        skipped_sources=tuple(sorted(set(skipped_sources), key=_SOURCE_ORDER.__getitem__)),
    )


# --- rotation -------------------------------------------------------------------------------


def rotation_quota(holdings: int, cycle: int) -> tuple[int, int]:
    """`(q, k)` for `holdings` names and a cycle of `cycle` sessions: q = ⌈H / C⌉ names a day
    research every holding within k = ⌈H / q⌉ <= C days (`(0, 0)` without holdings)."""
    if holdings < 0 or cycle < 1:
        raise ValueError(f"need holdings >= 0 and cycle >= 1, got {holdings} and {cycle}")
    if holdings == 0:
        return 0, 0
    q = math.ceil(holdings / cycle)
    return q, math.ceil(holdings / q)


def rotation_reasons(ages: Mapping[str, int | None], cycle: int) -> dict[str, QueueReason]:
    """The `rotation` reasons of the holdings whose `ages` (sessions since the last research,
    `None` = never) are given (module docstring, **Rotation**)."""
    q, k = rotation_quota(len(ages), cycle)
    floor = max(1, cycle - k)

    def stale(age: int | None) -> bool:
        return age is None or age >= floor

    order = sorted(
        (s for s, a in ages.items() if stale(a)),
        key=lambda s: (ages[s] is not None, -(ages[s] or 0), s),
    )
    picked = set(order[:q]) | {s for s, a in ages.items() if a is None or a >= cycle}
    out: dict[str, QueueReason] = {}
    for s in sorted(picked):
        age = ages[s]
        if age is None:
            out[s] = QueueReason(source=ScreenSource.ROTATION, score=1.0, detail="never researched")
        else:
            out[s] = QueueReason(
                source=ScreenSource.ROTATION,
                score=min(age / cycle, 1.0),
                detail=f"last researched {age} sessions ago (cycle {cycle})",
            )
    return out


# --- sources --------------------------------------------------------------------------------


@dataclass(frozen=True)
class HoldingScan:
    """What the registry says about the holdings on one day: their `reasons` (trigger, review
    due, rotation), their `ages` (sessions since the last research; `None` = never) and the
    holdings `researched_today` (left out of every source)."""

    reasons: tuple[tuple[str, QueueReason], ...]
    ages: Mapping[str, int | None]
    researched_today: frozenset[str]


def _sessions_since(calendar: TradingCalendar, last: date, day: date) -> int:
    """Sessions after `last` up to and including `day` (0 when `day` <= `last`)."""
    if day <= last:
        return 0
    return len(calendar.sessions(last + timedelta(days=1), day))


def holding_reasons(
    registry: ThesisRegistry,
    holdings: Collection[str],
    *,
    day: date,
    cycle: int,
    calendar: TradingCalendar,
) -> HoldingScan:
    """The holdings' sources on `day` (`thesis_trigger`, `review_due`, `rotation`), read from
    `registry` point in time: only rows whose day is on or before `day` (module docstring)."""
    found: list[tuple[str, QueueReason]] = []
    ages: dict[str, int | None] = {}
    today: set[str] = set()
    for symbol in sorted(set(holdings)):
        record = registry.current(symbol, as_of=day)
        if record is None:
            ages[symbol] = None
            continue
        last = record.thesis.as_of
        if last >= day:
            today.add(symbol)
            continue
        ages[symbol] = _sessions_since(calendar, last, day)
        when = record.day.isoformat()
        if record.status in FINISHED:
            reason = _why(ScreenSource.THESIS_TRIGGER, f"thesis {record.status.value} on {when}")
        elif record.event == "review":
            reason = _why(ScreenSource.THESIS_TRIGGER, f"review ({record.review_reason}) on {when}")
        elif record.review_due is not None and record.review_due <= day:
            reason = _why(ScreenSource.REVIEW_DUE, f"review due {record.review_due.isoformat()}")
        else:
            continue
        found.append((symbol, reason))
    found.extend(rotation_reasons(ages, cycle).items())
    return HoldingScan(reasons=tuple(found), ages=ages, researched_today=frozenset(today))


def _why(source: ScreenSource, detail: str) -> QueueReason:
    return QueueReason(source=source, score=1.0, detail=detail)


def alpha_reasons(frame: pd.DataFrame, config: ScreeningConfig) -> dict[str, QueueReason]:
    """The `alpha_extreme` reasons of an alpha frame (`atlas.quant.alpha` contract; a broken
    frame is a `ValueError`): the top and bottom `alpha_decile` of its `score`."""
    checked = check_alpha_frame(frame)
    n = len(checked)
    side = math.floor(n * config.alpha_decile + 1e-12)
    if n < config.alpha_min_names or side == 0:
        return {}
    ranked = sorted(zip(checked["score"], checked.index, strict=True))
    out: dict[str, QueueReason] = {}
    for rank, (score, symbol) in enumerate(ranked, start=1):
        if side < rank <= n - side:
            continue
        pct = (rank - 0.5) / n
        where = "bottom" if rank <= side else "top"
        out[str(symbol)] = QueueReason(
            source=ScreenSource.ALPHA_EXTREME,
            score=min(2 * abs(pct - 0.5), 1.0),
            detail=f"{where} {config.alpha_decile:g} of {n}: score {score:+.2f}",
        )
    return out


def earnings_reasons(
    view: DataView, names: Sequence[str], config: ScreeningConfig
) -> dict[str, QueueReason]:
    """The `earnings` reasons of `names`: their next known earnings date d calendar days after
    the view's day, 0 <= d <= `earnings_window_days`."""
    window = config.earnings_window_days
    frame = view.events(names, horizon_days=max(window, 1))
    own = frame[(frame["event_type"] == "earnings") & frame["symbol"].isin(list(names))]
    out: dict[str, QueueReason] = {}
    for symbol, when in sorted(zip(own["symbol"], own["event_date"], strict=True)):
        d = (when - view.day).days
        if not 0 <= d <= window or str(symbol) in out:
            continue
        out[str(symbol)] = QueueReason(
            source=ScreenSource.EARNINGS,
            score=1 - d / (window + 1),
            detail=f"earnings {when.isoformat()} ({d} days)",
        )
    return out


def move_z(returns: pd.DataFrame, config: ScreeningConfig) -> pd.Series:
    """The z-score of each column's last return (module docstring, `unusual_move`): the last
    row minus that row's cross-sectional median (raw returns when fewer than `move_min_names`
    names have one), over the sample std of the same residual over the rows before it (at
    least `move_min_obs` of them). Names without a last return, with too short a history or a
    zero std are left out; sorted by symbol."""
    if len(returns) < 2:
        return pd.Series(dtype="float64")
    counts = returns.notna().sum(axis=1)
    market = returns.median(axis=1, skipna=True).where(counts >= config.move_min_names, 0.0)
    resid = returns.sub(market.fillna(0.0), axis=0)
    last, history = resid.iloc[-1], resid.iloc[:-1]
    std = history.std(ddof=1)
    enough = history.notna().sum() >= config.move_min_obs
    z = last / std
    keep = last.notna() & enough & (std > 0) & np.isfinite(z)
    return z[keep].astype("float64").sort_index()


def unusual_moves(z: pd.Series, config: ScreeningConfig, day: date) -> dict[str, QueueReason]:
    """The `unusual_move` reasons of move z-scores `z` of the session `day`: |z| > `move_z`,
    score min(|z| / `z_full`, 1)."""
    out: dict[str, QueueReason] = {}
    for symbol, value in z.items():
        if abs(value) > config.move_z:
            out[str(symbol)] = QueueReason(
                source=ScreenSource.UNUSUAL_MOVE,
                score=min(abs(value) / config.z_full, 1.0),
                detail=f"move z {value:+.1f} on {day.isoformat()}",
            )
    return out


def move_reasons(
    view: DataView, names: Sequence[str], config: ScreeningConfig
) -> dict[str, QueueReason]:
    """The `unusual_move` reasons of `names` on the view's last known session."""
    returns = view.returns(names, config.move_lookback + 1)
    if returns.empty:
        return {}
    return unusual_moves(move_z(returns, config), config, returns.index[-1].date())


def news_spikes(volume: pd.DataFrame, config: ScreeningConfig) -> dict[str, QueueReason]:
    """The `news_spike` reasons of article counts `volume` (`DataView.news_volume`: bucket 0
    the last 24 hours): z = (c0 - mu) / sqrt(max(mu, 1)) > `news_z` with mu the mean of the
    other buckets, and c0 >= `news_min_articles`; score min(z / `z_full`, 1)."""
    out: dict[str, QueueReason] = {}
    for symbol, row in volume.iterrows():
        counts = row.to_numpy(dtype="float64")
        today, mean = counts[0], float(counts[1:].mean())
        z = (today - mean) / math.sqrt(max(mean, 1.0))
        if today >= config.news_min_articles and z > config.news_z:
            out[str(symbol)] = QueueReason(
                source=ScreenSource.NEWS_SPIKE,
                score=min(z / config.z_full, 1.0),
                detail=f"{int(today)} articles in 24 h vs {mean:.1f} a day (z {z:+.1f})",
            )
    return out


def news_reasons(
    view: DataView, names: Sequence[str], config: ScreeningConfig
) -> dict[str, QueueReason]:
    """The `news_spike` reasons of `names` over the last `news_lookback_days` days."""
    return news_spikes(view.news_volume(names, config.news_lookback_days), config)


# --- cost and budget ------------------------------------------------------------------------


@dataclass(frozen=True)
class CostEstimate:
    """The estimated cost of one name's deep research: `usd` (margin included), the number of
    researched `names` the ledger average is over (0 for a default), and its `source`:
    `ledger`, `default` (too few names in the ledger, or no ledger) or `fixed` (config)."""

    usd: float
    names: int
    source: Literal["ledger", "default", "fixed"]


def _first_call(record: UsageRecord, config: ScreeningCostConfig) -> bool:
    """A paid first call of the counting agent: one researched name (an attempt lost after
    delivery, status `no_answer`, is spend but not an answer: its retry is the name's call)."""
    return (
        record.run_id is not None
        and record.agent == config.count_agent
        and record.step == config.first_step
        and record.attempt == 1
        and not record.cache_hit
        and record.status != "no_answer"
    )


def estimate_cost_per_name(ledger: CostLedger | None, config: ScreeningCostConfig) -> CostEstimate:
    """The cost of one name's deep research (module docstring, **Cost**). Runs are taken
    whole, newest first (by their latest paid first call), until they hold at least
    `lookback_names` names; calls outside any run are left out (they cannot be attributed)."""
    if config.mode == "fixed":
        return CostEstimate(usd=config.default_per_name_usd, names=0, source="fixed")
    default = CostEstimate(usd=config.default_per_name_usd, names=0, source="default")
    if ledger is None:
        return default
    records = ledger.records()
    names: dict[str, int] = {}
    newest: dict[str, tuple[datetime, str]] = {}
    for r in records:
        if _first_call(r, config):
            run = str(r.run_id)
            names[run] = names.get(run, 0) + 1
            newest[run] = max(newest.get(run, (r.ts, r.call_id)), (r.ts, r.call_id))
    chosen: set[str] = set()
    total = 0
    for run in sorted(names, key=lambda k: (newest[k], k), reverse=True):
        if total >= config.lookback_names:
            break
        chosen.add(run)
        total += names[run]
    if total < config.min_names:
        return default
    agents = set(config.agents)
    spent = math.fsum(
        r.cost_usd for r in records if r.run_id in chosen and r.agent in agents and not r.cache_hit
    )
    usd = spent / total * config.margin
    if usd <= 0:
        _log.warning("screening.zero_cost_estimate", names=total)
        return default
    return CostEstimate(usd=usd, names=total, source="ledger")


def day_budget_usd(
    config: AtlasConfig,
    ledger: CostLedger | None = None,
    *,
    billing_day: date | None = None,
    run_id: str | None = None,
) -> float:
    """The day's research budget (USD): `portfolio.screening.research_budget_usd`, never more
    than `llm.budgets.daily_usd` or `llm.budgets.per_run_usd` (the gateway refuses spend past
    them), lowered to what is left of them on the UTC `billing_day` and for `run_id` when a
    `ledger` is given; never below 0."""
    limits = config.llm.budgets
    budget = min(
        config.portfolio.screening.research_budget_usd, limits.daily_usd, limits.per_run_usd
    )
    if ledger is not None:
        if billing_day is None:
            raise ValueError("a ledger needs the UTC billing_day of the spend to subtract")
        budget = min(budget, limits.daily_usd - ledger.spent_on(billing_day))
        if run_id is not None:
            budget = min(budget, limits.per_run_usd - ledger.spent_in_run(run_id))
    return max(budget, 0.0)


# --- the screen -----------------------------------------------------------------------------

_Gather = Callable[[], Mapping[str, QueueReason]]


def _alpha_frame(view: DataView, alpha: pd.DataFrame | AlphaModel | None) -> pd.DataFrame:
    """The alpha frame of the day: `alpha` itself, `alpha.predict(view)`, or the multi-factor
    model's prediction when `alpha` is `None`."""
    if alpha is None:
        return MultiFactorModel().predict(view)
    if isinstance(alpha, pd.DataFrame):
        return alpha
    return alpha.predict(view)


def screen(
    view: DataView,
    *,
    registry: ThesisRegistry,
    holdings: Collection[str],
    cost: CostEstimate,
    budget_usd: float,
    alpha: pd.DataFrame | AlphaModel | None = None,
    audit: AuditLog | None = None,
) -> ResearchQueue:
    """The research queue of `view.day` (module docstring). `holdings` are the symbols held;
    `alpha` is an alpha frame, a model to run on `view`, or `None` for the multi-factor model;
    `audit`, when given, gets one `SCREENING` event (needs a run context)."""
    config = view.config.portfolio.screening
    calendar = TradingCalendar(config=view.config.calendar)
    day = view.day
    held = sorted({str(s) for s in holdings})
    scan = holding_reasons(
        registry, held, day=day, cycle=config.review_cycle_days, calendar=calendar
    )
    found: list[tuple[str, QueueReason]] = list(scan.reasons)
    counts: dict[str, int] = {}
    for _, r in scan.reasons:
        counts[r.source.value] = counts.get(r.source.value, 0) + 1
    skipped: list[ScreenSource] = []

    def run(source: ScreenSource, gather: _Gather) -> None:
        try:
            reasons = gather()
        except DataError as exc:
            _log.warning("screening.source_skipped", source=source.value, error=str(exc))
            skipped.append(source)
            return
        counts[source.value] = len(reasons)
        found.extend(reasons.items())

    universe_error: str | None = None
    try:
        names = sorted(set(view.universe(config.universe)) | set(held))
    except DataError as exc:
        universe_error = str(exc)
        _log.warning("screening.universe_unavailable", universe=config.universe, error=str(exc))
        names = held
    run(ScreenSource.ALPHA_EXTREME, lambda: alpha_reasons(_alpha_frame(view, alpha), config))
    run(ScreenSource.EARNINGS, lambda: earnings_reasons(view, names, config))
    run(ScreenSource.UNUSUAL_MOVE, lambda: move_reasons(view, names, config))
    run(ScreenSource.NEWS_SPIKE, lambda: news_reasons(view, names, config))
    merged = merge_reasons(found)
    held_set = set(held)
    researched_today = scan.researched_today | {
        s for s in merged if s not in held_set and registry.for_day(s, day) is not None
    }
    candidates = {s: r for s, r in merged.items() if s not in researched_today}
    queue = select_queue(
        candidates,
        as_of=day,
        config=config,
        cost_per_name_usd=cost.usd,
        budget_usd=budget_usd,
        skipped_sources=skipped,
    )
    _log.info(
        "screening.queue",
        day=day.isoformat(),
        queued=len(queue.items),
        mandatory=sum(i.mandatory for i in queue.items),
        deferred=len(queue.deferred),
        candidates=len(candidates),
        sources=counts,
        skipped=[s.value for s in queue.skipped_sources],
        cost_per_name_usd=cost.usd,
        budget_usd=budget_usd,
    )
    if queue.deferred:
        _log.warning(
            "screening.mandatory_deferred",
            day=day.isoformat(),
            deferred=[i.symbol for i in queue.deferred],
        )
    if audit is not None:
        audit.record(
            EventType.SCREENING,
            AUDIT_ACTOR,
            {
                "queue": queue.model_dump(mode="json"),
                "cost": {"usd": cost.usd, "names": cost.names, "source": cost.source},
                "candidates": len(candidates),
                "sources": counts,
                "researched_today": sorted(researched_today),
                "universe": {"name": config.universe, "names": len(names), "error": universe_error},
            },
        )
    return queue
