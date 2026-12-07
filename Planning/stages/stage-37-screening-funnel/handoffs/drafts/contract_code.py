

class ScreenSource(StrEnum):
    """Why the screen (Stage 37) put a name in the research queue: a holding whose thesis
    fired a trigger, a holding due for its scheduled review, a holding due by rotation, a
    multi-factor alpha extreme, an upcoming earnings report, an unusual move, a news spike."""

    THESIS_TRIGGER = "thesis_trigger"
    REVIEW_DUE = "review_due"
    ROTATION = "rotation"
    ALPHA_EXTREME = "alpha_extreme"
    EARNINGS = "earnings"
    UNUSUAL_MOVE = "unusual_move"
    NEWS_SPIKE = "news_spike"


class QueueReason(AtlasModel):
    """One source's part of a queued name's priority: `score` in [0, 1] (how strongly the
    source points at the name) and a human `detail` (e.g. `z +3.4`)."""

    source: ScreenSource
    score: UnitInterval
    detail: str = ""


_COST_TOLERANCE = 1e-9
"""Float slack (USD) of the budget rule: `n x cost` may exceed the budget by rounding only."""


class QueueItem(AtlasModel):
    """One name for deep research: its `reasons` (one per source, at least one), its
    `priority` (the weighted sum of the reasons' scores, >= 0) and whether it is `mandatory`
    (queued before every optional name, whatever its priority)."""

    symbol: Symbol
    reasons: Annotated[tuple[QueueReason, ...], Field(min_length=1)]
    priority: Annotated[Real, Field(ge=0)]
    mandatory: bool

    @model_validator(mode="after")
    def _one_reason_per_source(self) -> Self:
        seen: set[ScreenSource] = set()
        for r in self.reasons:
            if r.source in seen:
                raise ValueError(f"source {r.source.value} appears twice")
            seen.add(r.source)
        return self

    @property
    def sources(self) -> tuple[ScreenSource, ...]:
        """The sources of the reasons, in order."""
        return tuple(r.source for r in self.reasons)


def _ranked(items: tuple[QueueItem, ...]) -> bool:
    keys = [(-i.priority, i.symbol) for i in items]
    return all(a < b for a, b in zip(keys, keys[1:], strict=False))


class ResearchQueue(AtlasModel):
    """The names that get deep LLM research on `as_of` (spec §5 step 5), within the budget.

    `items` are researched: mandatory ones first, then optional ones, each group by priority
    (descending, ties by symbol). `deferred` are mandatory names the budget could not pay for
    (they keep their claim and come first the next day); no optional name is queued while one
    is deferred. `cost_per_name_usd` is the estimated cost of one name's research and
    `budget_usd` the day's research budget (USD): `len(items) x cost_per_name_usd <=
    budget_usd` always holds. `max_names` caps the optional names (mandatory ones are not
    counted against it). `skipped_sources` were not screened (their data was missing).
    """

    as_of: date
    items: tuple[QueueItem, ...] = ()
    deferred: tuple[QueueItem, ...] = ()
    cost_per_name_usd: Annotated[Real, Field(gt=0)]
    budget_usd: Annotated[Real, Field(ge=0)]
    max_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=0)]
    skipped_sources: tuple[ScreenSource, ...] = ()

    @model_validator(mode="after")
    def _rules(self) -> Self:
        seen: set[str] = set()
        for i in (*self.items, *self.deferred):
            if i.symbol in seen:
                raise ValueError(f"{i.symbol} is queued twice")
            seen.add(i.symbol)
        mandatory = tuple(i for i in self.items if i.mandatory)
        optional = tuple(i for i in self.items if not i.mandatory)
        if self.items[: len(mandatory)] != mandatory:
            raise ValueError("mandatory items come first")
        if not (_ranked(mandatory) and _ranked(optional)):
            raise ValueError("items must be in priority order (descending, ties by symbol)")
        for i in self.deferred:
            if not i.mandatory:
                raise ValueError(f"deferred item {i.symbol} is not mandatory")
        if not _ranked(self.deferred):
            raise ValueError("deferred items must be in priority order (descending, ties by symbol)")
        if self.deferred and optional:
            raise ValueError("an optional name is queued while mandatory names are deferred")
        if len(optional) > self.max_names:
            raise ValueError(
                f"{len(optional)} optional names, more than max_names {self.max_names} allows"
            )
        cost = self.estimated_cost_usd
        if cost > self.budget_usd + _COST_TOLERANCE:
            raise ValueError(
                f"{len(self.items)} names at USD {self.cost_per_name_usd:g} each cost "
                f"USD {cost:g}, over the budget of USD {self.budget_usd:g}"
            )
        return self

    @property
    def symbols(self) -> tuple[str, ...]:
        """The queued symbols, in research order."""
        return tuple(i.symbol for i in self.items)

    @property
    def estimated_cost_usd(self) -> float:
        """The estimated cost of researching `items` (USD)."""
        return len(self.items) * self.cost_per_name_usd
