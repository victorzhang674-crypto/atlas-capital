"""Shared builders for the debate tests (Stage 35)."""

from collections.abc import Sequence
from datetime import date

from atlas.core.types import (
    AssetView,
    Claim,
    DebateEntry,
    DebatePhase,
    DebateRole,
    DebateTranscript,
    DebateTurn,
    Direction,
    MacroOutlook,
    debate_balance,
)

DAY = date(2024, 5, 1)
BULL, BEAR, RED = DebateRole.BULL, DebateRole.BEAR, DebateRole.RED_TEAM


def claim(text: str, *ids: str, strength: float = 0.5) -> Claim:
    return Claim(text=text, evidence_ids=ids, strength=strength)


def turn(
    speaker: DebateRole,
    *claims: Claim,
    concessions: Sequence[str] = (),
    questions: Sequence[str] = (),
) -> DebateTurn:
    return DebateTurn(
        speaker=speaker,
        claims=claims,
        concessions=tuple(concessions),
        questions_for_other_side=tuple(questions),
    )


def entry(rnd: int, phase: DebatePhase, t: DebateTurn, **kw: object) -> DebateEntry:
    return DebateEntry(round=rnd, phase=phase, turn=t, **kw)  # type: ignore[arg-type]


def default_entries() -> tuple[DebateEntry, ...]:
    """A full default-shaped debate: openings, rebuttals, critique, finals."""
    o, r, c, f = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
    return (
        entry(1, o, turn(BULL, claim("bull a", "rpt:x:summary"))),
        entry(1, o, turn(BEAR, claim("bear a", "rpt:y:summary"))),
        entry(2, r, turn(BULL, claim("[C:BEAR1.1] no", "rpt:x:summary"))),
        entry(2, r, turn(BEAR, claim("bear b", "rpt:y:risk:1"))),
        entry(3, c, turn(RED, claim("[C:BULL1.1] priced in", "rpt:x:summary"))),
        entry(3, f, turn(BULL, claim("bull final", "rpt:x:summary"))),
        entry(3, f, turn(BEAR, claim("bear final", "rpt:y:summary"))),
    )


def transcript(
    entries: Sequence[DebateEntry] = (), bull: int = 0, bear: int = 0, **kw: object
) -> DebateTranscript:
    return DebateTranscript(
        ticker="AAPL",
        as_of=DAY,
        entries=tuple(entries),
        bull_points=bull,
        bear_points=bear,
        balance=debate_balance(bull, bear),
        **kw,  # type: ignore[arg-type]
    )


def outlook(day: date = DAY, tilts: dict[str, float] | None = None) -> MacroOutlook:
    """A macro outlook of `day` (one view, one risk; tilts default to IT -0.2)."""
    return MacroOutlook(
        as_of=day,
        regime_summary="Late cycle [E:reg:1]",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("Recession risk",),
        asset_views=(
            AssetView(
                etf="SPY",
                direction=Direction.FLAT,
                conviction=0.4,
                horizon_days=63,
                evidence_ids=("reg:1",),
            ),
        ),
        sector_tilts={"Information Technology": -0.2} if tilts is None else tilts,
        risk_appetite=0.45,
        evidence=("reg:1",),
    )
