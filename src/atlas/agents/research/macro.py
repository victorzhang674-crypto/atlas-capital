"""`MacroEconomist`: reads the market regime, the macro dashboard, the market news, the
cross-asset moves and the macro event calendar, and writes the fund's daily `MacroOutlook`
(Stage 33; spec §5 step 4, §6: LLM + FRED + regime, deep tier).

`run(AgentContext(view, inputs={"regime": state}))` prefetches the five tools' evidence
(`macro_tools.prefetch`), offers the tools for other series, symbols or windows, and asks the
deep tier for a `MacroOutlook`. `inputs["regime"]` is the day's `RegimeState` (the fund graph
computes it first: `FundState.regime`); without it `prepare` computes it once per run with
`regime_at` (about 15 s on the full lake) and puts it into the run's inputs, so the tools, the
checks and `finalize` share it. If it cannot be computed (`DataError`), the run shows the
`gap:` item and is treated as *stressed* (fail safe).

The consistency validator (the brief): `stress_problems`. While the regime's stress flag is set
(or the regime is unknown), `risk_appetite` must be at most `agents.macro.stress_risk_appetite_cap`
unless the outlook's `stress_override` cites at least one *justifier*: a market-news,
dashboard, cross-asset or macro-event item of the prefetch (`macro_tools.justifiers`), never the
regime item, a `gap:` item or a coverage or none item. An override given while not stressed, or
one that cites no justifier, is a problem too. `check_output` runs it with the shape checks
(the as-of; every narrative cites an item inline; the regime summary cites the regime item and
names its labels and an ON stress flag; every number tagged; asset views on the macro ETFs,
once each, with a horizon in range; sector tilts on sectors of `sector_universe`);
`check_evidence` holds every number to the items cited in its sentence. Problems get the
framework's repair turn; any left make the outlook `low_quality`: each asset view's conviction
is capped at `agents.low_quality_confidence_cap` and the risk appetite at
`low_quality_risk_appetite_cap` (`cap_low_quality`; an outlook has no confidence).

`finalize_with_evidence` enforces the rule whatever the model answered: an override that is
needless or cites no justifier is dropped; an unjustified risk appetite above the cap under
stress is lowered to the cap. So every outlook that leaves the agent obeys it. It then sets
`evidence` to the model's list followed by every other id the outlook cites, in first-seen
order, without repeats, keeping only ids the run showed.

`MacroOutlookCache` runs the economist once per decision as-of for all its consumers (the
brief): the CIO, the macro pod and the analysts' context share one outlook and one LLM spend.
"""

import dataclasses
import re
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from types import TracebackType
from typing import Any, Final

from atlas.agents.base import AgentOutput, BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.evidence import TAG_RE, EvidenceLedger, check_citations
from atlas.agents.memory.retrieval import AgentMemory
from atlas.agents.research import checks
from atlas.agents.tools import macro_tools
from atlas.agents.tools.dataview_tools import default_tools
from atlas.agents.tools.macro_tools import MACRO_TOOLS, REGIME_ERROR, justifiers, prefetch
from atlas.agents.tools.registry import ToolRegistry
from atlas.agents.tools.technical_tools import given_regime
from atlas.core.config import AtlasConfig, MacroEconomistConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.pit import AsOf
from atlas.core.types.research import Evidence, MacroOutlook
from atlas.data.view import DataView
from atlas.llm.gateway import LLMGateway
from atlas.quant.regime import RegimeState

NARRATIVES: Final = ("regime_summary", "growth", "inflation", "policy", "credit")
"""The outlook's narrative fields: each must cite at least one evidence item inline."""

MEMORY_QUERY: Final = (
    "macro outlook: market regime, growth, inflation, policy, credit, risk appetite, asset views"
)
"""What the economist asks its memory for (Stage 27 recall, bound to the run's as-of)."""

RISK_SLACK: Final = 1e-9
"""Float slack on the stress cap: a risk appetite at the cap is within it."""

REGIME_TOOL: Final = "get_regime_state"

_JUSTIFY = (
    "the market news, dashboard, cross-asset or macro event items shown (news:, macro:, "
    "xasset:<ETF>:, evt:macro:)"
)


def macro_registry() -> ToolRegistry:
    """A registry with the built-in DataView tools (`default_tools`) and the five tools of
    `MACRO_TOOLS`."""
    return ToolRegistry([*default_tools().tools, *MACRO_TOOLS])


def is_stressed(regime: RegimeState | None) -> bool:
    """Whether the stress rule applies: the regime's stress flag is set, or there is no
    regime (it could not be computed: fail safe)."""
    return regime is None or regime.stress_flag


def _justified(outlook: MacroOutlook, allowed: frozenset[str]) -> bool:
    override = outlook.stress_override
    return override is not None and bool(set(override.evidence_ids) & allowed)


def stress_problems(
    outlook: MacroOutlook, stressed: bool, cap: float, allowed: frozenset[str]
) -> list[str]:
    """The consistency validator (see the module docstring): what is wrong with `outlook`'s
    risk appetite and override given whether the day is `stressed`, the stress `cap` (in
    [0, 1]) and the ids `allowed` to justify an override."""
    problems = []
    override = outlook.stress_override
    justified = _justified(outlook, allowed)
    if override is not None and not stressed:
        problems.append(
            "stress_override: the regime's stress flag is off today, so no override is "
            "needed: set stress_override to null"
        )
    elif override is not None and not justified:
        problems.append(
            f"stress_override: its evidence_ids ({', '.join(override.evidence_ids)}) include "
            f"none of {_JUSTIFY}: the regime item, a gap: item or a coverage item cannot "
            "justify it"
        )
    appetite = outlook.risk_appetite
    if stressed and appetite > cap + RISK_SLACK and not justified:
        problems.append(
            f"risk_appetite {appetite:g} is too high: while the regime's stress flag is ON (or "
            f"the regime could not be computed) it must be at most {cap:g}. Lower it, or keep it "
            f"and add a stress_override whose evidence_ids cite {_JUSTIFY} that justify it"
        )
    return problems


def _override_texts(outlook: MacroOutlook, *, each_sentence: bool = False) -> list[str]:
    """The override's explanation with its evidence ids as tags (they are its citations), so
    the number checks see what it rests on."""
    override = outlook.stress_override
    if override is None:
        return []
    if each_sentence:
        return [checks.with_citations(override.explanation, override.evidence_ids)]
    tags = " ".join(f"[E:{i}]" for i in override.evidence_ids)
    return [f"{override.explanation} {tags}"]


def _names(text: str, word: str) -> bool:
    """Whether `text` names `word` as a word, ignoring case ("higher" does not name HIGH)."""
    return re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE) is not None


def _names_start(text: str, word: str) -> bool:
    """Whether a word of `text` starts with `word`, ignoring case ("stressed" says "stress")."""
    return re.search(rf"\b{re.escape(word)}", text, re.IGNORECASE) is not None


class MacroEconomist(BaseAgent[MacroOutlook]):
    """The macro economist (spec §6: LLM + FRED + regime, deep tier, a `MacroOutlook`).

    `ctx.inputs["regime"]` (optional) is the day's `RegimeState`. `tool_registry` defaults to
    `macro_registry()`; the other keyword arguments are `BaseAgent`'s.
    """

    name = "macro_economist"
    tier = "deep"
    prompt_template = "macro_economist.j2"
    output_schema = MacroOutlook
    tools = tuple(tool.name for tool in MACRO_TOOLS)

    def __init__(self, gateway: LLMGateway, **kwargs: Any) -> None:
        if kwargs.get("tool_registry") is None:
            kwargs["tool_registry"] = macro_registry()
        super().__init__(gateway, **kwargs)

    @property
    def cache_size(self) -> int:
        """`agents.macro.cache_size` of the agent's config: the default size of a
        `MacroOutlookCache`."""
        return self._settings.macro.cache_size

    # --- the regime -----------------------------------------------------------------------------

    def prepare(self, ctx: AgentContext) -> AgentContext:
        """`ctx` with the day's regime in its inputs: as given, else computed once here
        (`regime_at`); a `DataError` puts its text under `REGIME_ERROR` instead (the run is then
        stressed and the regime tool reports that error, never a second attempt)."""
        if given_regime(ctx) is not None or ctx.inputs.get(REGIME_ERROR) is not None:
            return ctx
        try:
            extra: dict[str, Any] = {"regime": macro_tools.regime_at(ctx.view)}
        except DataError as exc:
            extra = {REGIME_ERROR: str(exc)}
        return dataclasses.replace(ctx, inputs={**ctx.inputs, **extra})

    @staticmethod
    def _error(ctx: AgentContext) -> str | None:
        error = ctx.inputs.get(REGIME_ERROR)
        return None if error is None else str(error)

    @staticmethod
    def _options(ctx: AgentContext) -> MacroEconomistConfig:
        return ctx.view.config.agents.macro

    def _stressed(self, ctx: AgentContext) -> bool:
        return is_stressed(given_regime(ctx))

    def _allowed(self, ctx: AgentContext) -> frozenset[str]:
        """The ids that may justify an override: `justifiers` of the run's prefetch."""
        return justifiers(self.gather(ctx))

    def _etfs(self, ctx: AgentContext) -> tuple[str, ...]:
        return macro_tools.macro_etfs(ctx.view)

    def _sectors(self, ctx: AgentContext) -> tuple[str, ...]:
        """The sectors of the `sector_universe` members at the as-of, sorted (reference data:
        today's sector of each member)."""
        view = ctx.view
        members = view.universe(self._options(ctx).sector_universe)
        found = {view.instrument(s).sector for s in members}
        return tuple(sorted(s for s in found if s))

    # --- the hooks ------------------------------------------------------------------------------

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return prefetch(ctx.view, given_regime(ctx), self._error(ctx))

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        settings = self._options(ctx)
        day = ctx.day.isoformat()
        return {
            "memories": ctx.recall(self.name, MEMORY_QUERY),
            "regime_id": f"regime:{day}:market",
            "regime_gap_id": f"gap:{macro_tools.SUBJECT}:{day}:{REGIME_TOOL}",
            "etfs": ", ".join(self._etfs(ctx)),
            "sectors": ", ".join(self._sectors(ctx)),
            "min_horizon": settings.min_horizon_days,
            "max_horizon": settings.max_horizon_days,
            "stress_cap": f"{settings.stress_risk_appetite_cap:g}",
        }

    def check_output(self, ctx: AgentContext, output: MacroOutlook) -> Sequence[str]:
        settings = self._options(ctx)
        problems = []
        if output.as_of != ctx.day:
            problems.append(f"as_of must be {ctx.day.isoformat()}, not {output.as_of.isoformat()}")
        for field in NARRATIVES:
            if not TAG_RE.search(getattr(output, field)):
                problems.append(
                    f"{field} must cite at least one evidence item inline with its [E:<id>] tag"
                )
        problems += self._regime_problems(ctx, output.regime_summary)
        uncited = []
        for field in NARRATIVES:
            uncited += [f"{field}: {s}" for s in checks.uncited_numbers(getattr(output, field))]
        for i, risk in enumerate(output.risks):
            uncited += [f"risks[{i}]: {s}" for s in checks.uncited_numbers(risk)]
        for text in _override_texts(output):
            uncited += [f"stress_override: {s}" for s in checks.uncited_numbers(text)]
        if uncited:
            problems.append(
                "every sentence that states a number needs an [E:<id>] tag of its evidence; "
                f"these have none: {checks.quote(uncited)}"
            )
        problems += self._view_problems(ctx, output, settings)
        problems += self._sector_problems(ctx, output)
        problems += stress_problems(
            output, self._stressed(ctx), settings.stress_risk_appetite_cap, self._allowed(ctx)
        )
        return problems

    def _regime_problems(self, ctx: AgentContext, summary: str) -> list[str]:
        day = ctx.day.isoformat()
        cited = set(TAG_RE.findall(summary))
        regime = given_regime(ctx)
        if regime is None:
            gap = f"gap:{macro_tools.SUBJECT}:{day}:{REGIME_TOOL}"
            if gap in cited:
                return []
            return [
                f"regime_summary must cite [E:{gap}]: the regime could not be computed today, "
                "so say so (the market is treated as stressed)"
            ]
        problems = []
        regime_id = f"regime:{day}:market"
        if regime_id not in cited:
            problems.append(f"regime_summary must cite the regime item [E:{regime_id}]")
        labels = (regime.vol_regime, regime.trend_regime)
        if not all(_names(summary, label) for label in labels):
            problems.append(
                f"regime_summary must name today's volatility regime {regime.vol_regime} and "
                f"trend regime {regime.trend_regime}, as the regime item writes them"
            )
        if regime.stress_flag and not _names_start(summary, "stress"):
            problems.append("regime_summary must say that the regime's stress flag is ON")
        return problems

    def _view_problems(
        self, ctx: AgentContext, output: MacroOutlook, settings: MacroEconomistConfig
    ) -> list[str]:
        etfs = self._etfs(ctx)
        low, high = settings.min_horizon_days, settings.max_horizon_days
        problems, seen = [], set()
        for i, view in enumerate(output.asset_views):
            if view.etf not in etfs:
                problems.append(
                    f"asset_views[{i}]: {view.etf} is not one of the macro ETFs ({', '.join(etfs)})"
                )
            elif view.etf in seen:
                problems.append(f"asset_views[{i}]: {view.etf} is named twice; keep one view")
            seen.add(view.etf)
            if not low <= view.horizon_days <= high:
                problems.append(
                    f"asset_views[{i}]: horizon_days {view.horizon_days} must be from {low} to "
                    f"{high} sessions"
                )
        return problems

    def _sector_problems(self, ctx: AgentContext, output: MacroOutlook) -> list[str]:
        sectors = self._sectors(ctx)
        known = {s.casefold() for s in sectors}
        return [
            f"sector_tilts: {key} is not a sector of the fund's universe; use one of: "
            f"{', '.join(sectors)}"
            for key in output.sector_tilts
            if key.casefold() not in known
        ]

    def check_evidence(
        self, ctx: AgentContext, output: MacroOutlook, evidence: EvidenceLedger
    ) -> Sequence[str]:
        texts = {item.id: item.text for item in evidence.items}
        others = {field: [getattr(output, field)] for field in NARRATIVES}
        others["stress_override"] = _override_texts(output, each_sentence=True)
        return checks.grounding_problems("", output.risks, texts, others)

    def cap_low_quality(self, ctx: AgentContext, output: MacroOutlook, cap: float) -> MacroOutlook:
        """Each asset view's conviction at most `cap` (`agents.low_quality_confidence_cap`) and
        the risk appetite at most `low_quality_risk_appetite_cap`."""
        appetite_cap = self._options(ctx).low_quality_risk_appetite_cap
        views = tuple(
            v.model_copy(update={"conviction": cap}) if v.conviction > cap else v
            for v in output.asset_views
        )
        update: dict[str, Any] = {}
        if views != output.asset_views:
            update["asset_views"] = views
        if output.risk_appetite > appetite_cap:
            update["risk_appetite"] = appetite_cap
        return output.model_copy(update=update) if update else output

    def finalize_with_evidence(
        self, ctx: AgentContext, output: MacroOutlook, evidence: EvidenceLedger
    ) -> MacroOutlook:
        """The enforcement and the evidence list (see the module docstring)."""
        cap = self._options(ctx).stress_risk_appetite_cap
        stressed = self._stressed(ctx)
        justified = _justified(output, self._allowed(ctx))
        update: dict[str, Any] = {}
        if output.stress_override is not None and not (stressed and justified):
            update["stress_override"] = None
        if stressed and not justified and output.risk_appetite > cap + RISK_SLACK:
            update["risk_appetite"] = cap
        enforced = output.model_copy(update=update)
        shown = set(evidence.ids)
        cited = dict.fromkeys([*enforced.evidence, *check_citations(enforced, ()).cited])
        return enforced.model_copy(update={"evidence": tuple(i for i in cited if i in shown)})


# --- the cache --------------------------------------------------------------------------------


@dataclass
class _Entry:
    """One decision day of `MacroOutlookCache`: its lock (one run at a time), the config and
    the lake (`DataView.lake_id`) of the run, and its result or the exception that stopped it."""

    day: date
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)
    done: bool = False
    config: AtlasConfig | None = None
    lake_id: str | None = None
    result: AgentOutput[MacroOutlook] | None = None
    error: BaseException | None = None
    traceback: TracebackType | None = None


class MacroOutlookCache:
    """The day's outlook, computed once per decision as-of for all its consumers (the brief).

    `get(view)` returns the `AgentOutput[MacroOutlook]` of `view`'s decision moment (keyed by
    `view.as_of.cutoff`): the first caller runs `agent` (with its `regime`, `memory` and run
    context), and every later or concurrent caller of that moment gets the same object; a
    per-day lock makes parallel graph branches wait for the one run instead of starting their
    own. A run that fails is cached as its exception, raised to every consumer of that day (no
    repeated spend); `invalidate(day)` forgets a day so the next `get` runs again. A `view`
    whose config or lake (`DataView.lake_id`) differs from the cached run's raises
    `ConfigError` (its outlook would not be the one the run made; Phase 4 checkpoint). A lake
    refreshed in place keeps its id: `invalidate` the days a refresh changed. At most `size`
    days are kept (default `agents.macro.cache_size` of the agent's config), the least recently
    used dropped first. Thread-safe. Across processes, the LLM cache (Stage 25) replays the
    same answers.
    """

    def __init__(self, agent: MacroEconomist, size: int | None = None) -> None:
        chosen = agent.cache_size if size is None else size
        if isinstance(chosen, bool) or not isinstance(chosen, int) or chosen < 1:
            raise ConfigError(f"MacroOutlookCache size must be a positive integer, got {chosen!r}")
        self._agent = agent
        self._size = chosen
        self._lock = threading.Lock()
        self._entries: OrderedDict[datetime, _Entry] = OrderedDict()

    @property
    def size(self) -> int:
        """The most decision days kept."""
        return self._size

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __contains__(self, day: object) -> bool:
        with self._lock:
            return any(entry.day == day for entry in self._entries.values())

    def days(self) -> tuple[date, ...]:
        """The decision days kept, least recently used first."""
        with self._lock:
            return tuple(entry.day for entry in self._entries.values())

    def _entry(self, view: DataView) -> _Entry:
        key = view.as_of.cutoff
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                entry = _Entry(day=view.day)
                self._entries[key] = entry
                while len(self._entries) > self._size:
                    self._entries.popitem(last=False)
            else:
                self._entries.move_to_end(key)
            return entry

    def get(
        self,
        view: DataView,
        *,
        regime: RegimeState | None = None,
        memory: AgentMemory | None = None,
    ) -> AgentOutput[MacroOutlook]:
        """The outlook of `view`'s decision moment (see the class docstring); `regime` is the
        day's `RegimeState` (computed by the agent when `None`)."""
        entry = self._entry(view)
        with entry.lock:
            if not entry.done:
                inputs = {} if regime is None else {"regime": regime}
                entry.config = view.config
                entry.lake_id = view.lake_id
                try:
                    entry.result = self._agent.run(AgentContext(view, memory=memory, inputs=inputs))
                except Exception as exc:  # cached for every consumer of the day, re-raised
                    entry.error, entry.traceback = exc, exc.__traceback__
                entry.done = True
            if entry.config != view.config:
                raise ConfigError(
                    f"the macro outlook of {view.day.isoformat()} was made with another config "
                    "than this view's; invalidate the day first"
                )
            if entry.lake_id != view.lake_id:
                raise ConfigError(
                    f"the macro outlook of {view.day.isoformat()} was made from another lake "
                    "than this view's; invalidate the day first"
                )
            if entry.error is not None:
                # From the run's own traceback each time: re-raising the one object would
                # otherwise add every consumer's frames to it.
                raise entry.error.with_traceback(entry.traceback)
            assert entry.result is not None
            return entry.result

    def invalidate(self, day: date | AsOf) -> bool:
        """Forget the outlook of `day` (a decision day, or an `AsOf`); whether one was kept."""
        target = day.day if isinstance(day, AsOf) else day
        with self._lock:
            keys = [k for k, entry in self._entries.items() if entry.day == target]
            for key in keys:
                del self._entries[key]
            return bool(keys)


__all__ = [
    "MEMORY_QUERY",
    "NARRATIVES",
    "REGIME_TOOL",
    "RISK_SLACK",
    "MacroEconomist",
    "MacroOutlookCache",
    "is_stressed",
    "macro_registry",
    "stress_problems",
]
