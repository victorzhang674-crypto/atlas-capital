"""The daily evaluation of a thesis and its review triggers (Stage 36, plan D4): every day the
registry's ACTIVE theses are checked by code, not by a model.

`review(record, context, config=..., calendar=...)` returns a `ReviewReport`; its `action` is
the first of:

1. `INVALIDATE`: a kill criterion is hit (the thesis is wrong); reason `kill_criterion`;
2. `EXPIRE`: the thesis is older than its horizon, in trading sessions after the entry day (a
   thesis exactly `horizon_days` sessions old is still alive); reason `expired`;
3. `REVIEW`: the thesis is due for the Director to look again, for any of: `earnings` (an
   earnings event happened since the version was published), `move_2sigma` (the simple return
   since the entry close is beyond `review_sigmas` sigmas of the thesis' own distribution,
   where sigma = (p90 - p10) / (2 x 1.2816), the normal spread of its stated 10-90 band; the
   thesis states its own uncertainty, so no volatility model is needed), `unknown_criterion`
   (a kill criterion could not be checked for want of data: a gap is never a pass);
4. `NONE`.

`evaluate_daily` runs `review` on every ACTIVE thesis and applies the action to the registry:
INVALIDATED / EXPIRED transitions (the note names the criterion hit), and for `REVIEW` a
`review` row that sets `review_due` to the day and `review_reason` to the reasons, written
once per reason set (the same reasons on later days add no row). `initial_review_due` is the
date a fresh thesis is first reviewed: its next known earnings date or the end of its horizon,
whichever comes first.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Final

from atlas.agents.thesis.kill_criteria import (
    CriterionResult,
    KillContext,
    evaluate_all,
    parse_criterion,
)
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.core.calendar import TradingCalendar
from atlas.core.config import DirectorConfig
from atlas.core.types import ThesisStatus

_Z90: Final = 1.2815515655446004
"""The 90th percentile of the standard normal: the 10-90 band of a normal is 2 x this x sigma."""


class ReviewAction(StrEnum):
    """What the daily evaluation of a thesis decides."""

    NONE = "none"
    REVIEW = "review"
    INVALIDATE = "invalidate"
    EXPIRE = "expire"


@dataclass(frozen=True)
class ReviewReport:
    """The evaluation of one thesis on one `day`: the `action`, the `reasons` (trigger codes,
    in a fixed order), a `detail` sentence, every criterion's `results`, the thesis' `age_days`
    (sessions since the entry day), the `move` since the entry close (`None` without a close)
    and the thesis' own `sigma`."""

    thesis_id: str
    ticker: str
    day: date
    action: ReviewAction
    reasons: tuple[str, ...]
    detail: str
    results: tuple[CriterionResult, ...]
    age_days: int
    move: float | None
    sigma: float


def thesis_sigma(p10: float, p90: float) -> float:
    """The sigma of the normal whose 10-90 band is (`p10`, `p90`)."""
    return (p90 - p10) / (2 * _Z90)


def _age(calendar: TradingCalendar, entry_day: date, day: date) -> int:
    if day <= entry_day:
        return 0
    return len(calendar.sessions(entry_day + timedelta(days=1), day))


def review(
    record: ThesisRecord,
    context: KillContext,
    *,
    config: DirectorConfig,
    calendar: TradingCalendar,
) -> ReviewReport:
    """Evaluate `record`'s thesis against `context` (see the module docstring)."""
    thesis = record.thesis
    results = evaluate_all((parse_criterion(text) for text in thesis.kill_criteria), context)
    age = _age(calendar, record.entry_day, context.day)
    sigma = thesis_sigma(thesis.exp_return.p10, thesis.exp_return.p90)
    close = context.last_close()
    move = close / context.entry_price - 1 if close is not None and math.isfinite(close) else None

    def report(action: ReviewAction, reasons: tuple[str, ...], detail: str) -> ReviewReport:
        return ReviewReport(
            thesis_id=thesis.id,
            ticker=thesis.ticker,
            day=context.day,
            action=action,
            reasons=reasons,
            detail=detail,
            results=results,
            age_days=age,
            move=move,
            sigma=sigma,
        )

    hits = [r.criterion.text for r in results if r.hit]
    if hits:
        return report(ReviewAction.INVALIDATE, ("kill_criterion",), "; ".join(hits))
    if age > thesis.horizon_days:
        detail = f"{age} sessions old, beyond its {thesis.horizon_days}-session horizon"
        return report(ReviewAction.EXPIRE, ("expired",), detail)
    reasons: list[str] = []
    details: list[str] = []
    events = context.events_since(thesis.as_of)
    if events is not None and "earnings" in events:
        reasons.append("earnings")
        details.append(f"earnings reported since {thesis.as_of.isoformat()}")
    if move is not None and abs(move) > config.review_sigmas * sigma:
        reasons.append("move_2sigma")
        details.append(f"moved {move:+.1%} since entry (sigma {sigma:.1%})")
    unknown = [r.criterion.text for r in results if r.status.value == "unknown"]
    if unknown:
        reasons.append("unknown_criterion")
        details.append("cannot check " + ", ".join(unknown))
    if reasons:
        return report(ReviewAction.REVIEW, tuple(reasons), "; ".join(details))
    return report(ReviewAction.NONE, (), "")


def initial_review_due(
    as_of: date, horizon_days: int, next_earnings: date | None, calendar: TradingCalendar
) -> date:
    """The first review date of a thesis made on `as_of`: `next_earnings` when it falls after
    `as_of` and before the horizon's end, else the end of the horizon (`horizon_days` sessions
    after `as_of`)."""
    end = calendar.offset(as_of, horizon_days)
    if next_earnings is not None and as_of < next_earnings < end:
        return next_earnings
    return end


def evaluate_daily(
    registry: ThesisRegistry,
    *,
    day: date,
    context_for: Callable[[ThesisRecord], KillContext],
    config: DirectorConfig,
    calendar: TradingCalendar,
    ticker: str | None = None,
) -> tuple[ReviewReport, ...]:
    """Evaluate every ACTIVE thesis of `registry` (only `ticker`'s when given) on `day`
    (`context_for` builds each one's `KillContext`) and apply the actions (see the module
    docstring); the reports come in ticker order."""
    reports: list[ReviewReport] = []
    for record in registry.active(ticker):
        out = review(record, context_for(record), config=config, calendar=calendar)
        thesis_id = record.thesis.id
        if out.action is ReviewAction.INVALIDATE:
            registry.transition(thesis_id, ThesisStatus.INVALIDATED, day=day, reason=out.detail)
        elif out.action is ReviewAction.EXPIRE:
            registry.transition(thesis_id, ThesisStatus.EXPIRED, day=day, reason=out.detail)
        elif out.action is ReviewAction.REVIEW:
            reason = ",".join(out.reasons)
            if record.review_reason != reason:
                registry.set_review(thesis_id, due=day, reason=reason, day=day)
        reports.append(out)
    return tuple(reports)


__all__ = [
    "ReviewAction",
    "ReviewReport",
    "evaluate_daily",
    "initial_review_due",
    "review",
    "thesis_sigma",
]
