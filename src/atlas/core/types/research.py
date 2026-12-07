"""Research contracts: analyst reports, macro outlooks, debate turns and investment theses.

Probabilities, confidences, convictions and strengths are in [0, 1]. Returns are simple
returns over the stated horizon; horizons are in trading days.
"""

import datetime as dt
from datetime import date
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BeforeValidator, Field, model_validator

from atlas.core.types.base import (
    AtlasModel,
    NameMap,
    NonEmptyStr,
    Real,
    UnitInterval,
    UtcDatetime,
    reject_bool,
)
from atlas.core.types.ids import ThesisId
from atlas.core.types.instruments import Symbol

HorizonDays = Annotated[int, BeforeValidator(reject_bool), Field(ge=1)]
"""A forecast or holding horizon in trading days (at least 1)."""


class Direction(StrEnum):
    """Which way a view points."""

    LONG = "LONG"
    SHORT = "SHORT"
    FLAT = "FLAT"

    @property
    def sign(self) -> int:
        """+1 for LONG, -1 for SHORT, 0 for FLAT."""
        return {"LONG": 1, "SHORT": -1, "FLAT": 0}[self.value]


class Signal(AtlasModel):
    """One named signal inside an analyst report (for example `valuation`); `strength` in
    [0, 1]; `evidence_ids` cite `Evidence.id`s."""

    name: NonEmptyStr
    direction: Direction
    strength: UnitInterval
    evidence_ids: tuple[NonEmptyStr, ...] = ()


class Timing(StrEnum):
    """When to act on a technical signal's direction (Stage 30): enter `NOW`, `WAIT_FOR_PULLBACK`
    to a better level, or `AVOID` entering (the only timing of a FLAT signal)."""

    NOW = "NOW"
    WAIT_FOR_PULLBACK = "WAIT_FOR_PULLBACK"
    AVOID = "AVOID"


StopFraction = Annotated[Real, Field(gt=0, lt=1)]
"""A stop distance as a fraction of the last close, strictly between 0 and 1 (0.08 = 8%)."""


class TechnicalSignal(Signal):
    """A signal of the technical analyst (Stage 30): a `Signal` plus its `timing` and
    `suggested_stop_pct`, the stop distance as a fraction of the last close (0.08 = a stop 8%
    below it for a LONG view, 8% above it for a SHORT view; `None` for a FLAT view)."""

    timing: Timing
    suggested_stop_pct: StopFraction | None = None


class Evidence(AtlasModel):
    """A citable piece of source material. `id` is a stable key from the source (for example
    `news:<article_id>`), not a minted id; `as_of` is when it became public (UTC)."""

    id: NonEmptyStr
    source: NonEmptyStr
    as_of: UtcDatetime
    text: NonEmptyStr
    url: str | None = None


class AnalystReport(AtlasModel):
    """One analyst's view of `ticker` on trading day `as_of`; `confidence` in [0, 1]."""

    ticker: Symbol
    as_of: date
    analyst: NonEmptyStr
    summary: NonEmptyStr
    signals: tuple[Signal, ...]
    risks: tuple[NonEmptyStr, ...]
    confidence: UnitInterval


class TechnicalReport(AnalystReport):
    """The technical analyst's report (Stage 30): an `AnalystReport` whose signals are
    `TechnicalSignal`s, so every consumer of an `AnalystReport` takes it."""

    signals: tuple[TechnicalSignal, ...]


class Impact(StrEnum):
    """The direction of a catalyst's expected effect on the stock's price (Stage 31):
    `POSITIVE`, `NEGATIVE`, or `MIXED` (could go either way, or both)."""

    POSITIVE = "POSITIVE"
    NEGATIVE = "NEGATIVE"
    MIXED = "MIXED"


class NewsCatalyst(AtlasModel):
    """An event or story expected to move the stock, as the news analyst reports it
    (Stage 31): its expected `date` if known (a day on or after the report's `as_of`), a
    `description`, the one `evidence_id` it rests on (an `Evidence.id` the run showed) and the
    `expected_impact` on the price. Distinct from the thesis's `Catalyst` (Stage 36's shape)."""

    date: dt.date | None = None
    description: NonEmptyStr
    evidence_id: NonEmptyStr
    expected_impact: Impact


class NewsReport(AnalystReport):
    """The news analyst's report (Stage 31): an `AnalystReport` plus its `catalysts`, so every
    consumer of an `AnalystReport` takes it."""

    catalysts: tuple[NewsCatalyst, ...] = ()


SentimentScore = Annotated[float, BeforeValidator(reject_bool), Field(ge=-1, le=1)]
"""A sentiment score on the lexicon's scale: -1 all negative, 0 neutral, +1 all positive."""


class ScoreDivergence(AtlasModel):
    """Why the sentiment analyst's score leaves the band around the numeric baseline
    (Stage 32): an `explanation` and the `evidence_ids` it rests on (at least one: a claim for
    the citation check). Which ids may justify a divergence is the analyst's rule."""

    explanation: NonEmptyStr
    evidence_ids: Annotated[tuple[NonEmptyStr, ...], Field(min_length=1)]


class SentimentReport(AnalystReport):
    """The sentiment analyst's report (Stage 32): an `AnalystReport` plus the analyst's
    `sentiment_score`, the numeric `baseline_score` it is anchored on (Stage 12's lexicon
    sentiment, set by the analyst, never taken from the model) and an optional `divergence`.
    Both scores are on the lexicon's scale, [-1, 1]; `None` means there is no score (no
    article in the baseline's window). Every consumer of an `AnalystReport` takes it."""

    sentiment_score: SentimentScore | None = None
    baseline_score: SentimentScore | None = None
    divergence: ScoreDivergence | None = None


class AssetView(AtlasModel):
    """The macro economist's view on one ETF; `conviction` in [0, 1]; horizon in trading
    days. `evidence_ids` (Stage 33) makes a view a claim for the citation check: it must cite
    the evidence it rests on."""

    etf: Symbol
    direction: Direction
    conviction: UnitInterval
    horizon_days: HorizonDays
    evidence_ids: tuple[NonEmptyStr, ...] = ()


class StressOverride(AtlasModel):
    """Why the macro economist's `risk_appetite` stays above the stress cap although the
    regime's stress flag is set (Stage 33, the brief's "unless justified"): an `explanation`
    and the `evidence_ids` it rests on (at least one: a claim for the citation check). Which
    ids may justify an override is the economist's rule."""

    explanation: NonEmptyStr
    evidence_ids: Annotated[tuple[NonEmptyStr, ...], Field(min_length=1)]


class MacroOutlook(AtlasModel):
    """The macro briefing for trading day `as_of` (fields per Stage 33's brief).

    `growth`, `inflation`, `policy` and `credit` are short narrative assessments;
    `sector_tilts` maps a sector (unique ignoring case) to a tilt in [-1, 1];
    `risk_appetite` is in [0, 1];
    `evidence` cites `Evidence.id`s;
    `stress_override` (Stage 33) justifies a `risk_appetite` above the stress cap while the
    regime's stress flag is set; `None` when no justification is given.
    """

    as_of: date
    regime_summary: NonEmptyStr
    growth: NonEmptyStr
    inflation: NonEmptyStr
    policy: NonEmptyStr
    credit: NonEmptyStr
    risks: tuple[NonEmptyStr, ...]
    asset_views: tuple[AssetView, ...]
    sector_tilts: NameMap[Annotated[Real, Field(ge=-1, le=1)]]
    risk_appetite: UnitInterval
    evidence: tuple[NonEmptyStr, ...]
    stress_override: StressOverride | None = None


class DebateRole(StrEnum):
    """Who speaks in a research debate."""

    BULL = "BULL"
    BEAR = "BEAR"
    RED_TEAM = "RED_TEAM"


class Claim(AtlasModel):
    """One argued point in a debate turn, citing evidence; `strength` in [0, 1]."""

    text: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...]
    strength: UnitInterval


class DebateTurn(AtlasModel):
    """One speaker's turn in the bull / bear / red-team debate (fields per Stage 35)."""

    speaker: DebateRole
    claims: tuple[Claim, ...]
    concessions: tuple[NonEmptyStr, ...] = ()
    questions_for_other_side: tuple[NonEmptyStr, ...] = ()


class DebatePhase(StrEnum):
    """Where a turn sits in the debate protocol (Stage 35), in protocol order: the openings
    (round 1), the rebuttals (rounds 2 on), the red team's critique, the final statements."""

    OPENING = "OPENING"
    REBUTTAL = "REBUTTAL"
    CRITIQUE = "CRITIQUE"
    FINAL = "FINAL"


_PHASE_ORDER = {phase: i for i, phase in enumerate(DebatePhase)}
_EXCHANGE = (DebatePhase.OPENING, DebatePhase.REBUTTAL)
Round = Annotated[int, BeforeValidator(reject_bool), Field(ge=1)]
Count = Annotated[int, BeforeValidator(reject_bool), Field(ge=0)]


def debate_balance(bull_points: int, bear_points: int) -> float:
    """`(bull - bear) / (bull + bear)` in [-1, 1] (0 when both are 0): the debate's balance
    from each side's uncontested cited opening and rebuttal claims (Stage 35); positive favours
    the bull."""
    if bull_points < 0 or bear_points < 0:
        raise ValueError(f"points must be non-negative, got {bull_points} and {bear_points}")
    total = bull_points + bear_points
    return 0.0 if total == 0 else (bull_points - bear_points) / total


class DebateEntry(AtlasModel):
    """One turn as a debate transcript keeps it (Stage 35): its `round` (1-based; the critique
    carries the round of the final statements that follow it), its `phase`, the validated
    `turn`, whether the debater's output was `low_quality` (citations or checks still failing
    after the repair turn), and the evidence ids it cited that the debate never showed
    (`dropped_ids`, removed from its claims)."""

    round: Round
    phase: DebatePhase
    turn: DebateTurn
    low_quality: bool = False
    dropped_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _fits_phase(self) -> Self:
        red = self.turn.speaker is DebateRole.RED_TEAM
        if red != (self.phase is DebatePhase.CRITIQUE):
            raise ValueError(
                f"a {self.phase.value} turn cannot be spoken by {self.turn.speaker.value}"
            )
        if (self.phase is DebatePhase.OPENING) != (self.round == 1) and self.phase in _EXCHANGE:
            raise ValueError(f"a {self.phase.value} turn cannot be in round {self.round}")
        return self


class DebateTranscript(AtlasModel):
    """The debate on `ticker` for decision day `as_of` (Stage 35).

    `entries` in the order spoken (openings, rebuttals, at most one critique, finals; the
    critique and the finals in the round after the last exchange round); `red_team_target`
    the side the red team attacked (`None`: both, the sides were level); `early_stop_round`
    the round after which the exchange stopped early (`None`: it ran every round);
    `bull_points` / `bear_points` each side's uncontested cited opening and rebuttal claims
    (`atlas.agents.debate.scoring`); `balance` =
    `debate_balance(bull_points, bear_points)` in [-1, 1] (positive favours the bull);
    `evidence` the ids of the items the debate showed (`atlas.agents.debate.evidence`);
    `discounted_inputs` the inputs that failed their checks after the repair turn (analyst roster
    names, `macro` for the day's outlook; Phase 4 checkpoint): claims resting only on their items
    were scored like uncited claims.
    """

    ticker: Symbol
    as_of: date
    entries: tuple[DebateEntry, ...] = ()
    red_team_target: DebateRole | None = None
    early_stop_round: Annotated[int, BeforeValidator(reject_bool), Field(ge=2)] | None = None
    bull_points: Count = 0
    bear_points: Count = 0
    balance: Annotated[Real, Field(ge=-1, le=1)] = 0.0
    evidence: tuple[NonEmptyStr, ...] = ()
    discounted_inputs: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.red_team_target is DebateRole.RED_TEAM:
            raise ValueError("red_team_target must be BULL, BEAR or None (both)")
        if abs(self.balance - debate_balance(self.bull_points, self.bear_points)) > 1e-12:
            raise ValueError(
                f"balance {self.balance} does not match bull_points {self.bull_points} and "
                f"bear_points {self.bear_points}"
            )
        phases = [_PHASE_ORDER[e.phase] for e in self.entries]
        if phases != sorted(phases):
            raise ValueError("entries must follow the protocol order")
        if sum(e.phase is DebatePhase.CRITIQUE for e in self.entries) > 1:
            raise ValueError("a debate has at most one critique")
        rounds = [e.round for e in self.entries]
        if rounds != sorted(rounds):
            raise ValueError("entry rounds must not decrease")
        exchange = [e.round for e in self.entries if e.phase in _EXCHANGE]
        closing = {e.round for e in self.entries if e.phase not in _EXCHANGE}
        if exchange and closing and closing != {max(exchange) + 1}:
            raise ValueError("the critique and the finals must be in the round after the exchange")
        return self

    @property
    def turns(self) -> tuple[DebateTurn, ...]:
        """The turns, in the order spoken."""
        return tuple(e.turn for e in self.entries)


class ReturnDistribution(AtlasModel):
    """Quantiles of the simple return over a horizon (0.05 = +5%); each >= -1 and ordered
    `p10 <= p50 <= p90`."""

    p10: Annotated[Real, Field(ge=-1)]
    p50: Annotated[Real, Field(ge=-1)]
    p90: Annotated[Real, Field(ge=-1)]

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.p10 <= self.p50 <= self.p90:
            raise ValueError(
                f"quantiles must satisfy p10 <= p50 <= p90, got {self.p10}, {self.p50}, {self.p90}"
            )
        return self


class Catalyst(AtlasModel):
    """An event expected to move the stock, with its expected date if known."""

    description: NonEmptyStr
    expected_date: date | None = None


class ThesisStatus(StrEnum):
    """Lifecycle state of an investment thesis (transitions are Stage 36's)."""

    ACTIVE = "ACTIVE"
    INVALIDATED = "INVALIDATED"
    CLOSED = "CLOSED"
    EXPIRED = "EXPIRED"


class InvestmentThesis(AtlasModel):
    """The Research Director's structured thesis on `ticker` (spec §7).

    `exp_return` is the distribution of the simple return over `horizon_days` trading days,
    not annualised (unlike `View.exp_return`, which is); `conviction` is in [0, 1];
    `kill_criteria` are checkable conditions in Stage 36's DSL (for example
    `price_below(300)`); `evidence` holds cited `Evidence.id`s.
    """

    id: ThesisId
    ticker: Symbol
    as_of: date
    direction: Direction
    exp_return: ReturnDistribution
    horizon_days: HorizonDays
    conviction: UnitInterval
    catalysts: tuple[Catalyst, ...] = ()
    kill_criteria: tuple[NonEmptyStr, ...]
    evidence: tuple[NonEmptyStr, ...]
    status: ThesisStatus = ThesisStatus.ACTIVE
