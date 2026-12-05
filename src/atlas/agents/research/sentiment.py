"""`SentimentAnalyst`: reads one stock's news sentiment (its numeric lexicon baseline, level,
trend and extremes over the last `series_days` sessions, set against the price), its social
posts when they are enabled and the short-interest stub, and writes a cited `SentimentReport`
anchored on the baseline (Stage 32).

`run(AgentContext(view, inputs={"symbol": "AAPL"}))` prefetches the three tools' evidence for
the symbol (`sentiment_tools.prefetch`), offers the tools for a comparison with another stock,
and asks the quick tier for a `SentimentReport` (an `AnalystReport` plus `sentiment_score`,
`baseline_score` and an optional `divergence`). The summary has five labelled sections
(`SECTIONS`); the signals are exactly `SIGNALS`.

The anchoring validator (the brief): `anchoring_problems` holds the model's `sentiment_score`
within `anchor_band` (`agents.sentiment`) of the baseline (`sentiment_tools.baseline`, Stage
12's decayed lexicon score) unless its `divergence` cites at least one *justifier*: an article
(`news:`) or a social post (`social:`) of the stock shown by the prefetch
(`sentiment_tools.justifiers`). A computed item, the short-interest stub or another stock's
item cannot justify it. Without a baseline the score must be null unless justified the same
way. `check_output` runs it with the shape checks, "every number cited" (Stage 29's rule, the
divergence's explanation included), the contrarian rule (`contrarian_problems`) and the
no-baseline rules; `check_evidence` holds the numbers of the summary, the risks and the
divergence to the items they cite. Problems get the framework's repair turn; any left make the
report `low_quality` (confidence capped).

`finalize` enforces the anchoring whatever the model answered: `baseline_score` is the exact
baseline (the model's value is replaced); a divergence that cites no justifier is dropped; a
missing score becomes the baseline; an unjustified score outside the band is moved to the
nearest edge of the band; an unjustified score without a baseline becomes null; without a
baseline the confidence is at most `no_baseline_confidence_cap`. So every report that leaves
the agent is anchored. A blocked symbol fails the run (`DataError`): no report, no new risk.
"""

import math
from collections.abc import Mapping, Sequence
from typing import Any

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.evidence import EvidenceLedger
from atlas.agents.research import checks
from atlas.agents.research.news import says_no_news
from atlas.agents.tools.dataview_tools import default_tools
from atlas.agents.tools.registry import ToolRegistry
from atlas.agents.tools.sentiment_tools import (
    SENTIMENT_TOOLS,
    SentimentReading,
    baseline,
    fmt_score,
    justifiers,
    percentile_bounds,
    prefetch,
    reading,
)
from atlas.core.config import SentimentAnalystConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import Direction, Evidence, SentimentReport
from atlas.llm.gateway import LLMGateway

SIGNALS = ("sentiment_level", "sentiment_trend", "contrarian")
"""The signals of a sentiment report, each exactly once."""

SECTIONS = (
    "Level vs trend",
    "Divergence from price",
    "Extremes and contrarian risk",
    "Source quality",
    "Score vs baseline",
)
"""The labelled sections of the summary, in order (`<label>:` at the start of a line)."""

MEMORY_QUERY = "{symbol} sentiment: level, trend, extremes, crowding, divergence from price"
"""What the analyst asks its memory for (Stage 27 recall, bound to the run's as-of)."""

SCORE_SLACK = 1e-9
"""Float slack on the band: a score at `baseline ± anchor_band` is inside it."""

_JUSTIFY = "the stock's own articles (news:) or social posts (social:)"


def sentiment_registry() -> ToolRegistry:
    """A registry with the built-in DataView tools (`default_tools`) and the three tools of
    `SENTIMENT_TOOLS`."""
    return ToolRegistry([*default_tools().tools, *SENTIMENT_TOOLS])


def _justified(report: SentimentReport, allowed: frozenset[str]) -> bool:
    return report.divergence is not None and bool(set(report.divergence.evidence_ids) & allowed)


def _band(baseline_score: float, band: float) -> str:
    """The band around `baseline_score` with its ends rounded inwards to two decimals (the
    lower end up, the upper end down), so a score written as either end is inside it, and cut
    to the scale [-1, 1] (a score beyond it fails the schema). Each end is the outermost whole
    cent that passes the validator's own test (`|score - baseline| <= band + SCORE_SLACK`, on
    the float a written two-decimal score parses to), so float noise can neither push an end
    outside nor pull it a cent in. Never empty for a band of at least 0.01 (the settings'
    least)."""

    def inside(cents: int) -> bool:
        return abs(cents / 100 - baseline_score) <= band + SCORE_SLACK

    low = math.floor((baseline_score - band) * 100)
    while low / 100 < baseline_score and not inside(low):
        low += 1
    high = math.ceil((baseline_score + band) * 100)
    while high / 100 > baseline_score and not inside(high):
        high -= 1
    return f"[{fmt_score(max(-1.0, low / 100))}, {fmt_score(min(1.0, high / 100))}]"


def anchoring_problems(
    report: SentimentReport,
    baseline_score: float | None,
    band: float,
    allowed: frozenset[str],
) -> list[str]:
    """The anchoring validator (see the module docstring): what is wrong with `report`'s score
    against `baseline_score` (`None`: no baseline) and the band `band` (score points), given
    the ids `allowed` to justify a divergence."""
    problems = []
    divergence = report.divergence
    justified = _justified(report, allowed)
    if divergence is not None and not justified:
        problems.append(
            f"divergence: its evidence_ids ({', '.join(divergence.evidence_ids)}) include none "
            f"of {_JUSTIFY} shown for it: a computed item (sent:, lexs:, soc:, si:, gap:) or "
            "another stock's item cannot justify a score away from the baseline"
        )
    score = report.sentiment_score
    if baseline_score is None:
        if score is not None and not justified:
            problems.append(
                "there is no numeric baseline today (no article in its window), so "
                f"sentiment_score must be null, not {fmt_score(score)}, unless a divergence "
                f"cites {_JUSTIFY}"
            )
        return problems
    if score is None:
        problems.append(
            f"sentiment_score is required: the numeric baseline is {fmt_score(baseline_score)}, "
            f"so give your score in {_band(baseline_score, band)} (or further away with a "
            "divergence citing the stock's own articles or posts)"
        )
    elif abs(score - baseline_score) > band + SCORE_SLACK and not justified:
        problems.append(
            f"sentiment_score {fmt_score(score)} is {abs(score - baseline_score):.2f} from the "
            f"numeric baseline {fmt_score(baseline_score)}, more than the band of {band:g}: move "
            f"it into {_band(baseline_score, band)}, or keep it and add a divergence whose "
            f"evidence_ids cite {_JUSTIFY} that show what the lexicon misreads"
        )
    return problems


def contrarian_problems(report: SentimentReport, level: SentimentReading) -> list[str]:
    """The contrarian rule: FLAT unless the baseline is extreme against the stock's own history
    (the level item's percentile, written as the level item writes it); never LONG after extreme
    optimism nor SHORT after extreme pessimism."""
    problems = []
    for signal in report.signals:
        if signal.name != "contrarian":
            continue
        direction = signal.direction
        if level.percentile is None:
            if direction is not Direction.FLAT:
                problems.append(
                    "contrarian: there is no percentile (no baseline or too short a history), "
                    f"so the contrarian signal must be FLAT, not {direction.value}"
                )
        elif level.extreme is None:
            if direction is not Direction.FLAT:
                problems.append(
                    "contrarian: the baseline is not extreme against the stock's own history "
                    f"(percentile {level.shown}), so the contrarian signal "
                    f"must be FLAT, not {direction.value}"
                )
        elif level.extreme == "high" and direction is Direction.LONG:
            problems.append(
                "contrarian: the baseline is an extreme high (percentile "
                f"{level.shown}), so a contrarian signal is SHORT (optimism "
                "may be overdone) or FLAT, not LONG"
            )
        elif level.extreme == "low" and direction is Direction.SHORT:
            problems.append(
                "contrarian: the baseline is an extreme low (percentile "
                f"{level.shown}), so a contrarian signal is LONG (pessimism "
                "may be overdone) or FLAT, not SHORT"
            )
    return problems


def _divergence_texts(report: SentimentReport, *, each_sentence: bool = False) -> list[str]:
    """The divergence's explanation with its evidence ids as tags (they are its citations), so
    the number checks see what it rests on."""
    if report.divergence is None:
        return []
    if each_sentence:
        return [
            checks.with_citations(report.divergence.explanation, report.divergence.evidence_ids)
        ]
    tags = " ".join(f"[E:{i}]" for i in report.divergence.evidence_ids)
    return [f"{report.divergence.explanation} {tags}"]


class SentimentAnalyst(BaseAgent[SentimentReport]):
    """The sentiment analyst (spec §6: LLM + tools, quick tier, an `AnalystReport`; the brief's
    score and its anchor ride in its `SentimentReport`).

    `ctx.inputs["symbol"]` names the stock. `tool_registry` defaults to `sentiment_registry()`;
    the other keyword arguments are `BaseAgent`'s.
    """

    name = "sentiment_analyst"
    tier = "quick"
    prompt_template = "sentiment_analyst.j2"
    output_schema = SentimentReport
    tools = tuple(tool.name for tool in SENTIMENT_TOOLS)

    def __init__(self, gateway: LLMGateway, **kwargs: Any) -> None:
        if kwargs.get("tool_registry") is None:
            kwargs["tool_registry"] = sentiment_registry()
        super().__init__(gateway, **kwargs)

    @staticmethod
    def symbol(ctx: AgentContext) -> str:
        """The run's stock, normalised; `ConfigError` without one."""
        raw = ctx.inputs.get("symbol")
        if not isinstance(raw, str) or not raw.strip():
            raise ConfigError("sentiment_analyst needs inputs['symbol'] (a ticker)")
        return normalize_symbol(raw)

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return prefetch(ctx.view, self.symbol(ctx))

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        symbol = self.symbol(ctx)
        config = ctx.view.config
        settings = config.agents.sentiment
        memories = ctx.recall(self.name, MEMORY_QUERY.format(symbol=symbol), symbol=symbol)
        high, low = percentile_bounds(settings.extreme_percentile)
        return {
            "symbol": symbol,
            "memories": memories,
            "series_days": settings.series_days,
            "band": f"{settings.anchor_band:g}",
            "extreme_high": high,
            "extreme_low": low,
            "lookback_days": config.data.sentiment.lookback_days,
            "empty_cap": f"{settings.no_baseline_confidence_cap:g}",
        }

    @staticmethod
    def _options(ctx: AgentContext) -> SentimentAnalystConfig:
        return ctx.view.config.agents.sentiment

    def _anchor(self, ctx: AgentContext) -> tuple[float | None, frozenset[str]]:
        """The baseline (`None` without one) and the ids that may justify a divergence."""
        symbol = self.symbol(ctx)
        return baseline(ctx.view, symbol), justifiers(prefetch(ctx.view, symbol))

    def _reading(self, ctx: AgentContext) -> SentimentReading | None:
        """The level item's numbers; `None` when the series cannot be computed (a gap)."""
        try:
            return reading(ctx.view, self.symbol(ctx))
        except DataError:
            if self.symbol(ctx) in ctx.view.blocked:
                raise
            return None

    def check_output(self, ctx: AgentContext, output: SentimentReport) -> Sequence[str]:
        symbol = self.symbol(ctx)
        settings = self._options(ctx)
        problems = []
        if output.ticker != symbol:
            problems.append(f"ticker must be {symbol}, not {output.ticker}")
        if output.as_of != ctx.day:
            problems.append(f"as_of must be {ctx.day.isoformat()}, not {output.as_of.isoformat()}")
        if output.analyst != self.name:
            problems.append(f'analyst must be "{self.name}", not "{output.analyst}"')
        names = [s.name for s in output.signals]
        if sorted(names) != sorted(SIGNALS):
            problems.append(
                "signals must be exactly "
                + ", ".join(SIGNALS)
                + " (each once); got "
                + (", ".join(names) or "none")
            )
        missing = checks.missing_sections(output.summary, SECTIONS)
        if missing:
            problems.append(
                "the summary needs these sections, in order, each starting a line with its "
                "label and a colon: " + ", ".join(f'"{m}:"' for m in missing)
            )
        uncited = checks.uncited_numbers(output.summary)
        for i, risk in enumerate(output.risks):
            uncited += [f"risks[{i}]: {s}" for s in checks.uncited_numbers(risk)]
        for text in _divergence_texts(output):
            uncited += [f"divergence: {s}" for s in checks.uncited_numbers(text)]
        if uncited:
            problems.append(
                "every sentence that states a number needs an [E:<id>] tag of its evidence; "
                f"these have none: {checks.quote(uncited)}"
            )
        base, allowed = self._anchor(ctx)
        problems += anchoring_problems(output, base, settings.anchor_band, allowed)
        level = self._reading(ctx)
        if level is not None:
            problems += contrarian_problems(output, level)
        if base is None:
            problems += self._no_baseline_problems(output, settings, ctx)
        return problems

    def _no_baseline_problems(
        self, output: SentimentReport, settings: SentimentAnalystConfig, ctx: AgentContext
    ) -> list[str]:
        cap = settings.no_baseline_confidence_cap
        days = ctx.view.config.data.sentiment.lookback_days
        problems = []
        if not says_no_news(checks.section_text(output.summary, SECTIONS[0], SECTIONS)):
            problems.append(
                "there is no numeric baseline today (no article in its window): say so plainly "
                'in "Level vs trend:" (for example "There are no news articles about this '
                f'stock in the last {days} days, so there is no baseline")'
            )
        if output.confidence > cap:
            problems.append(
                f"without a baseline the confidence must be at most {cap:g}, not "
                f"{output.confidence:g}"
            )
        for signal in output.signals:
            if signal.name == "sentiment_level" and signal.direction is not Direction.FLAT:
                problems.append(
                    "without a baseline the sentiment_level signal must be FLAT, not "
                    f"{signal.direction.value}"
                )
        return problems

    def check_evidence(
        self, ctx: AgentContext, output: SentimentReport, evidence: EvidenceLedger
    ) -> Sequence[str]:
        texts = {item.id: item.text for item in evidence.items}
        return checks.grounding_problems(
            output.summary,
            output.risks,
            texts,
            {"divergence": _divergence_texts(output, each_sentence=True)},
        )

    def finalize(self, ctx: AgentContext, output: SentimentReport) -> SentimentReport:
        """The enforcement (see the module docstring): every report that leaves the agent is
        anchored on the exact baseline."""
        settings = self._options(ctx)
        base, allowed = self._anchor(ctx)
        justified = _justified(output, allowed)
        update: dict[str, Any] = {"baseline_score": base}
        if output.divergence is not None and not justified:
            update["divergence"] = None
        score = output.sentiment_score
        if base is None:
            update["signals"] = tuple(
                signal.model_copy(update={"direction": Direction.FLAT, "strength": 0.0})
                if signal.name == "sentiment_level" and signal.direction is not Direction.FLAT
                else signal
                for signal in output.signals
            )
            if score is not None and not justified:
                update["sentiment_score"] = None
            cap = settings.no_baseline_confidence_cap
            if output.confidence > cap:
                update["confidence"] = cap
        elif score is None:
            update["sentiment_score"] = base
        elif not justified and abs(score - base) > settings.anchor_band + SCORE_SLACK:
            # The nearest edge of the band. It lies inside [-1, 1]: a score beyond it is in
            # [-1, 1] too, so the edge sits between the baseline and that score.
            band = settings.anchor_band
            update["sentiment_score"] = base + band if score > base else base - band
        return output.model_copy(update=update)


__all__ = [
    "MEMORY_QUERY",
    "SCORE_SLACK",
    "SECTIONS",
    "SIGNALS",
    "SentimentAnalyst",
    "anchoring_problems",
    "contrarian_problems",
    "sentiment_registry",
]
