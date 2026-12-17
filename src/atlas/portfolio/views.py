"""Collecting the pods' views for Black-Litterman (Stage 41, plan D2).

Everything here is the step *before* the maths: it takes the pods' `PodProposal`s and returns
flat rows, each with its return on the annual arithmetic basis, its effective confidence and
the reason any view was left out. Placing a row on the prior's basis needs the covariance and
the market betas, so that happens in `atlas.portfolio.black_litterman`.

**Units.** A `View.exp_return` is annualised by compounding (`(1 + r) ** (P / h) - 1`, the
Stage 04 contract). The maths uses annual *arithmetic* returns, the basis the annual
covariance `P x daily covariance` lives on: `arithmetic_annual` turns the former into the
latter, `(P / h) x ((1 + q) ** (h / P) - 1)`. Confidences are in [0, 1]; trust is a
non-negative multiplier. The effective confidence is `min(max_confidence, trust x c)`.

**What is dropped, and why** (each drop is listed, never guessed): `expired` (the sessions
elapsed since the proposal reach the view's horizon), `stale` (older than
`max_proposal_age_sessions`), `zero_confidence` (trust x c is 0) and `negligible_confidence`
(0 < trust x c < `min_confidence`).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from atlas.core.calendar import TradingCalendar
from atlas.core.config import BlackLittermanConfig, PodConfig
from atlas.core.errors import LookAheadError
from atlas.core.types import PodProposal

RESERVED_SOURCES = frozenset({"prior", "momentum", "clip"})
"""Names of the non-pod sources in the contributions of `ExpectedReturns`; no pod may use
them (compared case-insensitively)."""


class ViewBasis(StrEnum):
    """What a pod's view return is a return *of* (`PodConfig.view_basis`, plan R7)."""

    TOTAL = "total"
    EXCESS = "excess"
    SECTOR_RELATIVE = "sector_relative"


@dataclass(frozen=True)
class PlacedView:
    """One view that survived collection, on the maths' basis (annual, arithmetic).

    `q_raw`: the contract's annualised-compounded return. `q_arith`: the same on the
    arithmetic basis. `q_clipped`: `q_arith` limited to +-`max_abs_mu` (`clipped` says
    whether it was). `confidence_raw`: the pod's c. `trust`: the pod's trust. `confidence`:
    the effective confidence, `min(max_confidence, trust x c)` (`capped` says whether the
    cap bound). `horizon_factor`: the short-horizon shrink factor in (0, 1].
    `sessions_elapsed`: sessions between the proposal and the decision day.
    """

    pod: str
    ticker: str
    basis: ViewBasis
    horizon_days: int
    q_raw: float
    q_arith: float
    q_clipped: float
    clipped: bool
    confidence_raw: float
    trust: float
    confidence: float
    capped: bool
    horizon_factor: float
    sessions_elapsed: int


@dataclass(frozen=True)
class DroppedView:
    """A view left out, with the `reason` (`expired`, `stale`, `zero_confidence`,
    `negligible_confidence`; the black_litterman module adds `not_in_universe`, `no_sector`,
    `no_sector_peers`)."""

    pod: str
    ticker: str
    reason: str


@dataclass(frozen=True)
class ViewSet:
    """The collected views. `rows`: placed views, pods sorted by name, views in proposal order.
    `dropped`: every view left out, in the same order. `capped`: the rows whose confidence the
    cap bound. `weight_pods`: pods that sent `target_weights`, and `exit_pods`: pods that sent
    `exits`; both are ignored here (they are not views), sorted by name."""

    rows: tuple[PlacedView, ...]
    dropped: tuple[DroppedView, ...]
    capped: tuple[PlacedView, ...]
    weight_pods: tuple[str, ...]
    exit_pods: tuple[str, ...]


def arithmetic_annual(exp_return: float, horizon_days: int, *, sessions_per_year: int) -> float:
    """A contract view return (annualised by compounding) on the annual arithmetic basis.

    `exp_return`: `View.exp_return`, a fraction per year, > -1. `horizon_days`: the view's
    horizon in sessions, >= 1. `sessions_per_year`: P, >= 1 (252). The horizon return is
    recovered exactly, `(1 + q) ** (h / P) - 1`, and annualised linearly: `(P / h) x` that.
    So +-r over the horizon gives +-(P / h) x r. Raises `ValueError` for a return at or below
    -1 (below it: not a return), a non-finite return, or a non-positive horizon or P.
    """
    if sessions_per_year < 1:
        raise ValueError(f"sessions_per_year must be >= 1, got {sessions_per_year}")
    if horizon_days < 1:
        raise ValueError(f"horizon_days must be >= 1, got {horizon_days}")
    if not math.isfinite(exp_return) or exp_return < -1.0:
        raise ValueError(f"exp_return must be finite and >= -1, got {exp_return}")
    ratio = horizon_days / sessions_per_year
    return float((1.0 + exp_return) ** ratio - 1.0) / ratio


def effective_confidence(confidence: float, trust: float, *, max_confidence: float) -> float:
    """`min(max_confidence, trust x confidence)`: trust scales the confidence linearly and the
    cap keeps certainty out of reach of any pod. `confidence` in [0, 1], `trust` >= 0."""
    return min(max_confidence, trust * confidence)


def horizon_factor(horizon_days: int, short_horizon_days: int) -> float:
    """The short-horizon shrink factor `min(1, h / short)`: views shorter than
    `short_horizon_days` sessions are pulled toward the prior in that proportion."""
    if short_horizon_days < 1:
        raise ValueError(f"short_horizon_days must be >= 1, got {short_horizon_days}")
    return min(1.0, horizon_days / short_horizon_days)


def _trust_map(
    trust: Mapping[str, float] | None, pods: Mapping[str, PodConfig]
) -> Mapping[str, float]:
    if trust is None:
        return {}
    unknown = sorted(k for k in trust if k not in pods)
    if unknown:
        raise ValueError(
            f"trust names no configured pod: {unknown} (keys are pod ids such as {sorted(pods)})"
        )
    for pod, value in trust.items():
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"trust of pod {pod} must be finite and >= 0, got {value}")
    return trust


def _sessions_elapsed(calendar: TradingCalendar, proposal_day: date, as_of: date) -> int:
    """Sessions in (proposal_day, as_of]."""
    if proposal_day >= as_of:
        return 0
    return len(calendar.sessions(proposal_day + timedelta(days=1), as_of))


def collect_views(
    proposals: Sequence[PodProposal],
    *,
    as_of: date,
    pods: Mapping[str, PodConfig],
    trust: Mapping[str, float] | None,
    config: BlackLittermanConfig,
    calendar: TradingCalendar,
    sessions_per_year: int,
) -> ViewSet:
    """Flatten the pods' proposals into `PlacedView` rows and `DroppedView` records.

    `as_of` is the decision day; `pods` the configured pods (`AtlasConfig.pods`), which give
    each pod's view basis; `trust` maps pod id to trust (a missing pod gets
    `config.default_trust`). Order: pods sorted by name, views in proposal order. Raises
    `LookAheadError` for a proposal dated after `as_of`, and `ValueError` for a pod that is
    unconfigured, reserved (`prior`, `momentum`, `clip`) or sent two proposals, or for a bad
    trust map.
    """
    trusts = _trust_map(trust, pods)
    by_pod: dict[str, PodProposal] = {}
    for proposal in proposals:
        if proposal.pod.lower() in RESERVED_SOURCES:
            raise ValueError(f"pod name {proposal.pod!r} is reserved for a contribution source")
        if proposal.pod not in pods:
            raise ValueError(f"proposal of pod {proposal.pod!r}: no such configured pod")
        if proposal.pod in by_pod:
            raise ValueError(f"more than one proposal of pod {proposal.pod!r}")
        if proposal.as_of > as_of:
            raise LookAheadError(
                f"proposal {proposal.id} of {proposal.pod} is dated {proposal.as_of}, "
                f"after the decision day {as_of}"
            )
        by_pod[proposal.pod] = proposal

    rows: list[PlacedView] = []
    dropped: list[DroppedView] = []
    for pod in sorted(by_pod):
        proposal = by_pod[pod]
        basis = ViewBasis(pods[pod].view_basis)
        pod_trust = float(trusts.get(pod, config.default_trust))
        elapsed = _sessions_elapsed(calendar, proposal.as_of, as_of)
        for v in proposal.views:
            if elapsed >= v.horizon_days:
                dropped.append(DroppedView(pod, v.ticker, "expired"))
                continue
            if elapsed > config.max_proposal_age_sessions:
                dropped.append(DroppedView(pod, v.ticker, "stale"))
                continue
            scaled = pod_trust * v.confidence
            if scaled == 0.0:
                dropped.append(DroppedView(pod, v.ticker, "zero_confidence"))
                continue
            if scaled < config.min_confidence:
                dropped.append(DroppedView(pod, v.ticker, "negligible_confidence"))
                continue
            q_arith = arithmetic_annual(
                v.exp_return, v.horizon_days, sessions_per_year=sessions_per_year
            )
            q_clipped = max(-config.max_abs_mu, min(config.max_abs_mu, q_arith))
            rows.append(
                PlacedView(
                    pod=pod,
                    ticker=v.ticker,
                    basis=basis,
                    horizon_days=v.horizon_days,
                    q_raw=float(v.exp_return),
                    q_arith=q_arith,
                    q_clipped=q_clipped,
                    clipped=q_clipped != q_arith,
                    confidence_raw=float(v.confidence),
                    trust=pod_trust,
                    confidence=effective_confidence(
                        v.confidence, pod_trust, max_confidence=config.max_confidence
                    ),
                    capped=scaled > config.max_confidence,
                    horizon_factor=horizon_factor(v.horizon_days, config.short_horizon_days),
                    sessions_elapsed=elapsed,
                )
            )
    return ViewSet(
        rows=tuple(rows),
        dropped=tuple(dropped),
        capped=tuple(r for r in rows if r.capped),
        weight_pods=tuple(sorted(p for p, pr in by_pod.items() if pr.target_weights is not None)),
        exit_pods=tuple(sorted(p for p, pr in by_pod.items() if pr.exits)),
    )
