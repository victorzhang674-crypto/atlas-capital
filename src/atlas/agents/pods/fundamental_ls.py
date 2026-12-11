"""The Fundamental Long/Short pod (Stage 38, spec §8): LLM research theses → `PodProposal`.

This module holds the deterministic part (plan D3, D4); the PM agent that chooses among the
eligible theses is added in task 6.

**Numbers come from the thesis, never from the model** (`thesis_view`): `exp_return` is the
thesis p50 (a simple return over `horizon_days`) annualised, `(1 + p50) ** (252 / h) - 1`;
`confidence` is the thesis conviction x the PM's `agent_trust` (clipped to [0, 1]);
`horizon_days` is the thesis horizon.

**Rules** (`apply_rules`), applied after the PM's choices (`opens`, discretionary `exits`):

- a held name whose thesis is missing or not ACTIVE (INVALIDATED, EXPIRED, CLOSED) exits; so
  does one whose thesis turned FLAT (no edge left), one whose side the mandate no longer
  allows, and one the PM exits;
- a held name whose ACTIVE thesis keeps its side is held, even below `min_conviction` (the
  threshold gates opening; the kill criteria and the Director's revisions handle weakening);
- a held name whose thesis flipped side is re-opened on the new side ("flip") only if the
  new thesis is eligible and the PM chose it, otherwise it exits;
- a new name opens only if its thesis is ACTIVE, non-FLAT, has conviction ≥ `min_conviction`
  (the thesis's own conviction, not x trust: plan D2), its side is allowed, and the PM chose
  it;
- `max_names`: holds (and flips) come first (if they alone exceed the cap, the
  lowest-conviction ones exit); the remaining slots go to the chosen opens by conviction,
  greedily; at equal conviction a name whose sector already has an opposite-side position
  (held or chosen) goes first when `pair_within_sector`, then by symbol. Pairing only breaks
  ties: it never opens a name below the threshold.

Every decision is logged (`pod.rule`, with ticker, action and reason).
"""

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Literal

from atlas.agents.pods.base import PodBook
from atlas.core.config import OpenRules, PodMandate
from atlas.core.logging import get_logger
from atlas.core.types import Direction, InvestmentThesis, ThesisStatus, View

_log = get_logger(__name__)

TRADING_DAYS = 252
"""Trading days per year, for annualising a horizon return."""

_TOLERANCE = 1e-12

Action = Literal["open", "hold", "flip", "exit", "skip"]


@dataclass(frozen=True)
class Decision:
    """What the rules did with `ticker`, and why (one sentence)."""

    ticker: str
    action: Action
    reason: str


@dataclass(frozen=True)
class RuleOutcome:
    """The views to propose (sorted by ticker), the names to exit (sorted) and every
    decision (sorted by ticker)."""

    views: tuple[View, ...]
    exits: tuple[str, ...]
    decisions: tuple[Decision, ...]


def thesis_view(thesis: InvestmentThesis, *, trust: float) -> View:
    """The pod's view on the thesis' ticker: annualised p50, conviction x trust, horizon."""
    horizon = thesis.horizon_days
    annual = (1.0 + thesis.exp_return.p50) ** (TRADING_DAYS / horizon) - 1.0
    confidence = min(1.0, max(0.0, thesis.conviction * trust))
    return View(
        ticker=thesis.ticker, exp_return=annual, confidence=confidence, horizon_days=horizon
    )


def _side(thesis: InvestmentThesis) -> int:
    return {Direction.LONG: 1, Direction.SHORT: -1, Direction.FLAT: 0}[thesis.direction]


def _side_allowed(side: int, mandate: PodMandate) -> bool:
    return mandate.long_allowed if side > 0 else mandate.short_allowed if side < 0 else True


def _open_problem(thesis: InvestmentThesis, rules: OpenRules, mandate: PodMandate) -> str | None:
    """Why `thesis` may not open a position (None when it may)."""
    if thesis.status is not ThesisStatus.ACTIVE:
        return f"thesis is {thesis.status.value}"
    if thesis.direction is Direction.FLAT:
        return "a FLAT thesis opens nothing"
    if thesis.conviction < rules.min_conviction - _TOLERANCE:
        return (
            f"conviction {thesis.conviction:.2f} is below min_conviction {rules.min_conviction:.2f}"
        )
    if not _side_allowed(_side(thesis), mandate):
        return f"the mandate does not allow a {thesis.direction.value} position"
    return None


def eligible_opens(
    theses: Mapping[str, InvestmentThesis],
    book: PodBook,
    rules: OpenRules,
    mandate: PodMandate,
) -> tuple[str, ...]:
    """The tickers the PM may choose to open (sorted): not held on the thesis' side and
    passing the open rules (a held name whose thesis flipped side is eligible to flip)."""
    return tuple(
        ticker
        for ticker, thesis in sorted(theses.items())
        if book.side(ticker) != _side(thesis) and _open_problem(thesis, rules, mandate) is None
    )


def apply_rules(
    *,
    theses: Mapping[str, InvestmentThesis],
    book: PodBook,
    opens: Collection[str],
    exits: Collection[str],
    rules: OpenRules,
    mandate: PodMandate,
    sector: Callable[[str], str | None],
) -> RuleOutcome:
    """Apply the open, hold and exit rules to the PM's choices (see the module docstring).

    `theses` maps each ticker to its current thesis (any status); `opens` and `exits` are
    the PM's choices (`opens` empty when the PM failed: nothing new opens)."""
    decisions: dict[str, Decision] = {}
    kept: dict[str, InvestmentThesis] = {}  # held or flipped, with the thesis they follow

    def decide(ticker: str, action: Action, reason: str) -> None:
        decisions[ticker] = Decision(ticker, action, reason)

    chosen = set(opens)
    for ticker in book.names:
        thesis = theses.get(ticker)
        if thesis is None:
            decide(ticker, "exit", "held without a thesis")
        elif thesis.status is not ThesisStatus.ACTIVE:
            decide(ticker, "exit", f"thesis is {thesis.status.value}")
        elif thesis.direction is Direction.FLAT:
            decide(ticker, "exit", "thesis turned FLAT: no edge left")
        elif not _side_allowed(_side(thesis), mandate):
            decide(
                ticker, "exit", f"the mandate does not allow a {thesis.direction.value} position"
            )
        elif ticker in exits:
            decide(ticker, "exit", "the PM exits it")
        elif _side(thesis) != book.side(ticker):
            problem = _open_problem(thesis, rules, mandate) or (
                None if ticker in chosen else "the PM did not choose it"
            )
            if problem is None:
                decide(ticker, "flip", f"thesis flipped to {thesis.direction.value}")
                kept[ticker] = thesis
            else:
                decide(ticker, "exit", f"thesis flipped to {thesis.direction.value}; {problem}")
        else:
            decide(ticker, "hold", f"ACTIVE {thesis.direction.value} thesis, conviction "
                                   f"{thesis.conviction:.2f}")  # fmt: skip
            kept[ticker] = thesis
    for ticker in sorted(set(exits) - set(book.names)):
        _log.info("pod.rule.ignored", ticker=ticker, reason="the PM exits a name not held")

    if len(kept) > mandate.max_names:
        ranked = sorted(kept, key=lambda t: (-kept[t].conviction, t))
        for ticker in ranked[mandate.max_names :]:
            decide(ticker, "exit", f"beyond max_names {mandate.max_names} (lowest conviction)")
            del kept[ticker]

    candidates: dict[str, InvestmentThesis] = {}
    for ticker in sorted((set(theses) | chosen) - set(book.names)):
        thesis = theses.get(ticker)
        problem = "no thesis" if thesis is None else _open_problem(thesis, rules, mandate)
        if problem is None and ticker not in chosen:
            problem = "the PM did not choose it"
        if problem is not None or thesis is None:
            decide(ticker, "skip", problem or "no thesis")
        else:
            candidates[ticker] = thesis

    slots = mandate.max_names - len(kept)
    selected: dict[str, InvestmentThesis] = {}

    def paired(ticker: str) -> bool:
        if not rules.pair_within_sector:
            return False
        own = sector(ticker)
        if own is None:
            return False
        side = _side(candidates[ticker])
        partners = {**kept, **selected}
        return any(_side(t) == -side and sector(p) == own for p, t in partners.items())

    remaining = dict(candidates)
    while remaining and len(selected) < slots:
        best = min(remaining, key=lambda t: (-remaining[t].conviction, not paired(t), t))
        selected[best] = remaining.pop(best)
        reason = f"conviction {selected[best].conviction:.2f} >= {rules.min_conviction:.2f}"
        decide(best, "open", reason + ("; pairs a sector position" if paired(best) else ""))
    for ticker in remaining:
        decide(ticker, "skip", f"beyond max_names {mandate.max_names} (holds first, then "
                               "conviction)")  # fmt: skip

    for decision in sorted(decisions.values(), key=lambda d: d.ticker):
        _log.info(
            "pod.rule", ticker=decision.ticker, action=decision.action, reason=decision.reason
        )
    follow = {**kept, **selected}
    return RuleOutcome(
        views=tuple(thesis_view(follow[t], trust=rules.agent_trust) for t in sorted(follow)),
        exits=tuple(sorted(d.ticker for d in decisions.values() if d.action == "exit")),
        decisions=tuple(sorted(decisions.values(), key=lambda d: d.ticker)),
    )
