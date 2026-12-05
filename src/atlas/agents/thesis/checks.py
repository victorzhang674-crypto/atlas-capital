"""The Director's draft checks (Stage 36, plan D5): `director_problems` lists what is wrong
with a `DirectorDraft`, each problem one sentence the model gets in its repair turn (problems
left after it make the thesis `low_quality`). The checks are deterministic.

1. **Return band:** `p90 - p10` within `min_band`..`max_band` (a zero-width band claims
   certainty; quantile order and `p10 >= -1` are the contract's own rules).
2. **Direction vs the median:** LONG needs `p50 >= edge_band`, SHORT `p50 <= -edge_band`,
   FLAT `|p50| <= edge_band`.
3. **Conviction vs the debate:** `conviction <= conviction_floor + conviction_slope *
   |balance|`, and LONG against a balance <= -`against_balance` (SHORT: >= +) needs a
   `divergence_note`. A note that cites evidence lifts both limits; a note that does not
   cite is itself a problem and lifts nothing.
4. **Kill criteria:** 1..`max_kill_criteria`; each parses and suits the direction; no
   duplicates (after normalisation); at least one **hard stop** (a drawdown, or a price level
   on the adverse side: below for LONG, above for SHORT, either for FLAT); none vacuous
   (a price level already hit at `last_close`, a date not after the as-of, a metric not in
   the catalog shown to the model).
5. **Horizon** within `min_horizon_days`..`max_horizon_days`; a catalyst's date is after the
   as-of.
6. **Evidence:** at least `min_evidence` distinct cited items; the rationale is at most
   `rationale_max_chars` long and cites (`[E:<id>]`). That the cited ids exist is Stage 26's
   citation check, not repeated here.

A revision (`has_prior`) must say what changed (`changes_from_prior`); a first thesis has
nothing to change from.
"""

from collections.abc import Collection
from datetime import date

from atlas.agents.evidence import TAG_RE
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.kill_criteria import (
    Criterion,
    DateIsPast,
    DrawdownFromEntry,
    MetricAbove,
    MetricBelow,
    PriceAbove,
    PriceBelow,
    check_for_direction,
    parse_criterion,
)
from atlas.core.config import DirectorConfig
from atlas.core.errors import ThesisError
from atlas.core.types import Direction


def _cites(text: str) -> bool:
    return TAG_RE.search(text) is not None


def _is_hard_stop(criterion: Criterion, direction: Direction) -> bool:
    if isinstance(criterion, DrawdownFromEntry):
        return True
    if isinstance(criterion, PriceBelow):
        return direction is not Direction.SHORT
    if isinstance(criterion, PriceAbove):
        return direction is not Direction.LONG
    return False


def _vacuous(criterion: Criterion, last_close: float, as_of: date) -> str | None:
    """Why `criterion` is already decided on the decision day, or `None`."""
    if isinstance(criterion, PriceBelow) and float(criterion.level) >= last_close:
        return (
            f"{criterion.text} is already hit by the last close {last_close:g}: "
            "put the level below it"
        )
    if isinstance(criterion, PriceAbove) and float(criterion.level) <= last_close:
        return (
            f"{criterion.text} is already hit by the last close {last_close:g}: "
            "put the level above it"
        )
    if isinstance(criterion, DateIsPast) and criterion.day <= as_of:
        return f"{criterion.text} has already passed on {as_of.isoformat()}: use a later date"
    return None


def _kill_problems(
    draft: DirectorDraft,
    config: DirectorConfig,
    last_close: float,
    as_of: date,
    metrics: Collection[str],
) -> list[str]:
    texts = draft.kill_criteria
    if not texts:
        return [f"Give 1 to {config.max_kill_criteria} kill criteria."]
    problems: list[str] = []
    if len(texts) > config.max_kill_criteria:
        problems.append(
            f"Give at most {config.max_kill_criteria} kill criteria (you gave {len(texts)})."
        )
    parsed: list[Criterion] = []
    failed = False
    for text in texts:
        try:
            criterion = parse_criterion(text)
            check_for_direction(criterion, draft.direction)
        except ThesisError as error:
            problems.append(str(error))
            failed = True
            continue
        if any(criterion.text == other.text for other in parsed):
            problems.append(f"duplicate kill criterion {criterion.text}: list each once.")
            continue
        parsed.append(criterion)
    for criterion in parsed:
        why = _vacuous(criterion, last_close, as_of)
        if why:
            problems.append(f"Kill criterion {why}.")
        if isinstance(criterion, (MetricBelow, MetricAbove)) and criterion.metric not in metrics:
            problems.append(
                f"Kill criterion {criterion.text}: metric {criterion.metric!r} is not in the "
                f"catalog ({', '.join(sorted(metrics)) or 'empty'})."
            )
    if not failed and not any(_is_hard_stop(c, draft.direction) for c in parsed):
        if draft.direction is Direction.FLAT:
            # a FLAT thesis is refused a drawdown (`check_for_direction`): offer only prices
            stop = "Add a hard stop: price_below or price_above (a FLAT thesis has no drawdown)."
        else:
            side = "price_below" if draft.direction is Direction.LONG else "price_above"
            stop = (
                f"Add a hard stop: drawdown_from_entry or {side} on the adverse side of a "
                f"{draft.direction.value} thesis."
            )
        problems.append(stop)
    return problems


def director_problems(
    draft: DirectorDraft,
    *,
    config: DirectorConfig,
    balance: float,
    last_close: float,
    as_of: date,
    metrics: Collection[str],
    has_prior: bool,
) -> tuple[str, ...]:
    """The problems of `draft` (module docstring), `balance` being the debate balance in
    [-1, 1], `last_close` the last close before the decision (the units of a price level),
    `as_of` the decision day, `metrics` the catalog a `metric_*` criterion may name and
    `has_prior` whether an ACTIVE thesis on the symbol is being revised."""
    problems: list[str] = []
    dist = draft.exp_return
    width = dist.p90 - dist.p10
    if width < config.min_band - 1e-12 or width > config.max_band + 1e-12:
        problems.append(
            f"The 10-90 band p90 - p10 is {width:.3f}; it must be between "
            f"{config.min_band:g} and {config.max_band:g} (simple return over the horizon)."
        )
    edge = config.edge_band
    median = dist.p50
    direction = draft.direction
    if direction is Direction.LONG and median < edge - 1e-12:
        problems.append(
            f"A LONG thesis needs a median (p50) of at least {edge:+.3f}, not {median:+.3f}."
        )
    elif direction is Direction.SHORT and median > -edge + 1e-12:
        problems.append(
            f"A SHORT thesis needs a median (p50) of at most {-edge:+.3f}, not {median:+.3f}."
        )
    elif direction is Direction.FLAT and abs(median) > edge + 1e-12:
        problems.append(
            f"A FLAT thesis needs a median (p50) within +/-{edge:g}, not {median:+.3f}."
        )
    note = draft.divergence_note.strip()
    note_lifts = bool(note) and _cites(note)
    if note and not _cites(note):
        problems.append("divergence_note must cite the evidence behind it with [E:<id>] tags.")
    cap = config.conviction_floor + config.conviction_slope * abs(balance)
    if draft.conviction > cap + 1e-12 and not note_lifts:
        problems.append(
            f"conviction {draft.conviction:.2f} is above {cap:.2f}, the most a debate balance "
            f"of {balance:+.2f} supports: lower it, or explain in divergence_note."
        )
    against = (direction is Direction.LONG and balance <= -config.against_balance + 1e-12) or (
        direction is Direction.SHORT and balance >= config.against_balance - 1e-12
    )
    if against and not note_lifts:
        winner = "bear" if direction is Direction.LONG else "bull"
        problems.append(
            f"The {direction.value} thesis goes against the debate (balance {balance:+.2f}, the "
            f"{winner} side won): justify it in divergence_note with citations."
        )
    problems.extend(_kill_problems(draft, config, last_close, as_of, metrics))
    if not config.min_horizon_days <= draft.horizon_days <= config.max_horizon_days:
        problems.append(
            f"horizon_days must be between {config.min_horizon_days} and "
            f"{config.max_horizon_days} trading days, not {draft.horizon_days}."
        )
    for catalyst in draft.catalysts:
        if catalyst.expected_date is not None and catalyst.expected_date <= as_of:
            problems.append(
                f"catalyst {catalyst.description!r} is dated {catalyst.expected_date.isoformat()}, "
                f"not after the as-of {as_of.isoformat()}."
            )
    distinct = len(set(draft.evidence))
    if distinct < config.min_evidence:
        problems.append(
            f"Cite at least {config.min_evidence} distinct report items in evidence "
            f"(you cited {distinct})."
        )
    rationale = draft.rationale
    if len(rationale) > config.rationale_max_chars:
        problems.append(
            f"rationale is {len(rationale)} characters: keep it to {config.rationale_max_chars}."
        )
    if not _cites(rationale):
        problems.append("The rationale must cite its evidence with [E:<id>] tags.")
    if has_prior and not draft.changes_from_prior.strip():
        problems.append("changes_from_prior must say what changed from the prior thesis.")
    if not has_prior and draft.changes_from_prior.strip():
        problems.append("changes_from_prior must be empty: there is no prior thesis.")
    return tuple(problems)


__all__ = ["director_problems"]
