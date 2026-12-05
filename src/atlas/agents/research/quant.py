"""`QuantAnalyst`: explains what the deterministic quant models say about one stock (Stage 34).

The exact-number validator (the brief: "numbers in the output match the tool numbers
exactly"): `misstated_numbers` finds the sentences of a text that write a number which no
evidence item cited in the same sentence states **with the same sign and value** (no rounding,
unlike Stage 29's `ungrounded_numbers`). `signed_numbers` reads the numbers: a `-`, a minus
sign (U+2212) or a `+` right before a number, and not after a letter, a digit or `_`, is its
sign (`-1.23`, `(-0.4)`, `[-1, 1]`; `12-1` and `momentum_12_1` are unsigned); an unsigned number
must match a non-negative one. Evidence tags and ISO dates are left out of the text; a date in
the evidence states its year (`FY2024`), not its month or day. Numbers are matched by value, as
Stage 29's check: `0.5` matches `0.50`, and a number matches any number of the same value its
cited items state.

`QuantAnalyst`: `run(AgentContext(view, inputs={"symbol": "AAPL", "quant": inputs}))` prefetches
the four tools' evidence for the symbol and the deterministic summary (`quant_tools.prefetch`),
offers the tools for a peer, and asks the quick tier for an `AnalystReport` with five labelled
sections (`SECTIONS`) and exactly the signals `SIGNAL_NAMES`. `inputs["quant"]` is the day's
`QuantInputs` (the fund graph builds it once per day with the stored risk model); without it,
`prepare` builds one from the view (`build_quant_inputs`, no risk model: agent code reads only
through the `DataView`), and the factor and crowding items are gaps that say so. Inputs of
another day or type are a `ConfigError` before any LLM call; an unknown or blocked symbol a
`DataError` (no report, no new risk).

`signal_problems` holds the signals to the deterministic pre-summary
(`quant_tools.quant_summary`): exactly `SIGNAL_NAMES`, each with the summary's direction and
strength and citing its `qsum:` item. `check_output` adds the report's ticker, day and analyst,
the sections, "every number cited" (Stage 29's rule) and the no-alpha confidence cap;
`check_evidence` the exact numbers. Problems get the framework's repair turn; any left make the
report `low_quality` (confidence capped).

`finalize_with_evidence` enforces the brief whatever the model answered: the signals are always
the deterministic ones; a summary with a number its cited items do not state (or with an
untagged number) is replaced by `fallback_summary` (each section from its items' own text,
every sentence tagged); a risk with such a number is dropped; with no alpha model scoring the
name the confidence is at most `no_alpha_confidence_cap`. So every report that leaves the
agent writes only the tools' numbers.
"""

import dataclasses
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.evidence import TAG_RE, EvidenceLedger
from atlas.agents.research import checks
from atlas.agents.tools.dataview_tools import default_tools
from atlas.agents.tools.quant_tools import (
    QUANT_TOOLS,
    SIGNAL_NAMES,
    QuantSummary,
    prefetch,
    quant_inputs,
    quant_summary,
)
from atlas.agents.tools.registry import ToolRegistry
from atlas.core.config import QuantAnalystConfig
from atlas.core.errors import ConfigError
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import AnalystReport, Evidence, Signal
from atlas.llm.gateway import LLMGateway
from atlas.quant.agent_inputs import build_quant_inputs

SECTIONS = (
    "Alpha scores",
    "Factor exposures",
    "Crowding",
    "Pair relationships",
    "Bottom line",
)
"""The labelled sections of the summary, in order (`<label>:` at the start of a line)."""

MEMORY_QUERY = "{symbol} quant: alpha scores, factor exposures, crowding, pairs"
"""What the analyst asks its memory for (Stage 27 recall, bound to the run's as-of)."""

NOT_GIVEN = (
    "not given to the analyst: the fund graph passes the day's stored risk model in inputs['quant']"
)
"""Why a risk model or factor returns are missing when `prepare` builds the inputs itself."""

_SECTION_OF = (
    ("qalpha:", SECTIONS[0]),
    ("qrisk:", SECTIONS[1]),
    (":get_factor_exposures", SECTIONS[1]),
    ("qcrowd:", SECTIONS[2]),
    (":get_crowding", SECTIONS[2]),
    ("qpair:", SECTIONS[3]),
    (":get_pair_relationships", SECTIONS[3]),
    ("qsum:", SECTIONS[4]),
)

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_SIGNS = {"-": -1, "\u2212": -1, "+": 1}
_WORD = re.compile(r"[A-Za-z0-9_]")


# Bind the tool's unambiguous metric labels. Free-form paraphrases still go through the
# signed-value check, because the report format has no structured metric references.
_METRIC = re.compile(
    r"(?<![\w-])(?P<label>percentile|hedge ratio|hurst exponent|cointegration p-value|"
    r"return correlation|spread z-score|expected residual return|expected abnormal drift|"
    r"factor share of variance|full-score return|quant_score)"
    r"\s+(?:(?:is|of)\s+)?(?P<value>[+\u2212-]?\d+(?:\.\d+)?)(?P<unit>%?)",
    re.IGNORECASE,
)


def _metrics(text: str) -> list[tuple[str, Decimal, str]]:
    return [
        (match["label"].casefold(), Decimal(match["value"].replace("\u2212", "-")), match["unit"])
        for match in _METRIC.finditer(text)
    ]


def _year(match: re.Match[str]) -> str:
    return match.group()[:4]


def _signed(text: str) -> list[Decimal]:
    """The numbers of `text` with their signs (see the module docstring); no tag or date
    removal."""
    out = []
    for match in _NUMBER.finditer(text):
        value = Decimal(match.group().replace(",", ""))
        start = match.start()
        sign = text[start - 1] if start >= 1 else ""
        before = text[start - 2] if start >= 2 else ""
        if sign in _SIGNS and not _WORD.match(before):
            value = value.copy_abs() * _SIGNS[sign]
        out.append(value)
    return out


def signed_numbers(text: str) -> list[Decimal]:
    """The numbers written in `text` with their signs, evidence tags and ISO dates left out
    (module docstring)."""
    return _signed(_ISO_DATE.sub(" ", TAG_RE.sub(" ", text)))


def _pool(text: str) -> list[Decimal]:
    """The numbers an evidence item states: its signed numbers, a date counting as its year."""
    return _signed(_ISO_DATE.sub(_year, text))


def _unstated(
    sentence: str, evidence: Mapping[str, str], *, tagged_only: bool
) -> list[Decimal] | None:
    """The numbers `sentence` writes that the known items it cites do not state; `None` when
    `tagged_only` and it cites no known item."""
    stated = signed_numbers(sentence)
    if not stated:
        return []
    known = [t for t in dict.fromkeys(TAG_RE.findall(sentence)) if t in evidence]
    if tagged_only and not known:
        return None
    pool = {n for t in known for n in _pool(evidence[t])}
    missing = [n for n in stated if n not in pool]
    claimed = _metrics(TAG_RE.sub(" ", sentence))
    if not claimed:
        return missing
    metrics = {metric for tag in known for metric in _metrics(evidence[tag])}
    unlabelled = {n for tag in known for n in _pool(_METRIC.sub(" ", evidence[tag]))}
    for label, value, unit in claimed:
        if value in pool and value not in unlabelled and (label, value, unit) not in metrics:
            missing.append(value)
    return missing


def misstated_numbers(
    text: str, evidence: Mapping[str, str], *, tagged_only: bool = False
) -> list[str]:
    """The sentences of `text` that write a number no evidence item they cite states with the
    same sign and value (`evidence`: id to text; unknown tags hold nothing). With
    `tagged_only`, sentences citing no known item are left out (the uncited-number check and
    the citation check report them)."""
    return [s for s in checks.sentences(text) if _unstated(s, evidence, tagged_only=tagged_only)]


def _listed(label: str, text: str, evidence: Mapping[str, str]) -> list[str]:
    out = []
    for sentence in checks.sentences(text):
        unstated = _unstated(sentence, evidence, tagged_only=True)
        if unstated:
            numbers = ", ".join(dict.fromkeys(str(n) for n in unstated))
            out.append(f'"{label}{sentence[: checks.QUOTE_CHARS]}" (not stated: {numbers})')
    return out


def exact_number_problems(
    summary: str, risks: Sequence[str], evidence: Mapping[str, str]
) -> list[str]:
    """The exact-number problem of a report (its `summary` and `risks`, sentences citing a
    known item) as the repair-turn text, naming each listed sentence's numbers its cited items
    do not state (a quoted sentence is cut, its numbers are not), or no problem."""
    bad = _listed("", summary, evidence)
    for i, risk in enumerate(risks):
        bad += _listed(f"risks[{i}]: ", risk, evidence)
    if not bad:
        return []
    shown = "; ".join(bad[: checks.MAX_LISTED])
    more = f" and {len(bad) - checks.MAX_LISTED} more" if len(bad) > checks.MAX_LISTED else ""
    return [
        "every number must be written exactly as an evidence item cited in the same sentence "
        "writes it, with its sign and all its decimals (no rounding, no new numbers, no "
        "conversions): copy each number from the item whose [E:<id>] the sentence carries, or "
        f"drop it. These sentences write a number their cited items do not state: {shown}{more}"
    ]


def _shown(signal: Signal) -> str:
    return f"{signal.direction.value} with strength {signal.strength:.2f}"


def signal_problems(signals: Sequence[Signal], summary: QuantSummary) -> list[str]:
    """What is wrong with `signals` against the deterministic `summary` (module docstring)."""
    names = [s.name for s in signals]
    if sorted(names) != sorted(SIGNAL_NAMES):
        return [
            "signals must be exactly "
            + ", ".join(SIGNAL_NAMES)
            + " (each once), copied from the deterministic summary "
            + f"[E:{summary.item.id}]; got "
            + (", ".join(names) or "none")
        ]
    wanted = {s.name: s for s in summary.signals}
    problems = []
    for signal in signals:
        target = wanted[signal.name]
        if signal.direction is not target.direction or signal.strength != target.strength:
            problems.append(
                f"signal {signal.name} must be {_shown(target)}, exactly as the deterministic "
                f"summary [E:{summary.item.id}] states, not {_shown(signal)}"
            )
        if summary.item.id not in signal.evidence_ids:
            problems.append(
                f"signal {signal.name} must cite the deterministic summary {summary.item.id} in "
                "its evidence_ids"
            )
    return problems


def _section(evidence_id: str) -> str | None:
    for marker, label in _SECTION_OF:
        if evidence_id.startswith(marker) or evidence_id.endswith(marker):
            return label
    return None


def _tagged(item: Evidence) -> list[str]:
    """`item`'s sentences, each ending with its tag."""
    return [f"{s.rstrip('.').rstrip()} [E:{item.id}]." for s in checks.sentences(item.text)]


def fallback_summary(evidence: Sequence[Evidence]) -> str:
    """The deterministic summary that replaces a summary with a misstated number: each section
    (`SECTIONS`) made of its prefetched items' own sentences (`quant_tools.prefetch` order),
    every sentence tagged with its item, so it states exactly the tools' numbers."""
    parts: dict[str, list[str]] = {label: [] for label in SECTIONS}
    for item in evidence:
        label = _section(item.id)
        if label is not None:
            parts[label] += _tagged(item)
    return "\n".join(f"{label}: {' '.join(parts[label])}" for label in SECTIONS)


def quant_registry() -> ToolRegistry:
    """A registry with the built-in DataView tools (`default_tools`) and the four tools of
    `QUANT_TOOLS`."""
    return ToolRegistry([*default_tools().tools, *QUANT_TOOLS])


class QuantAnalyst(BaseAgent[AnalystReport]):
    """The quant analyst (spec §6: LLM explaining signals and factor risk, quick tier, an
    `AnalystReport`; module docstring).

    `ctx.inputs["symbol"]` names the stock; `ctx.inputs["quant"]` (optional) the day's
    `QuantInputs`. `tool_registry` defaults to `quant_registry()`; the other keyword arguments
    are `BaseAgent`'s.
    """

    name = "quant_analyst"
    tier = "quick"
    prompt_template = "quant_analyst.j2"
    output_schema = AnalystReport
    tools = tuple(tool.name for tool in QUANT_TOOLS)

    def __init__(self, gateway: LLMGateway, **kwargs: Any) -> None:
        if kwargs.get("tool_registry") is None:
            kwargs["tool_registry"] = quant_registry()
        super().__init__(gateway, **kwargs)

    @staticmethod
    def symbol(ctx: AgentContext) -> str:
        """The run's stock, normalised; `ConfigError` without one."""
        raw = ctx.inputs.get("symbol")
        if not isinstance(raw, str) or not raw.strip():
            raise ConfigError("quant_analyst needs inputs['symbol'] (a ticker)")
        return normalize_symbol(raw)

    @staticmethod
    def _options(ctx: AgentContext) -> QuantAnalystConfig:
        return ctx.view.config.agents.quant

    def prepare(self, ctx: AgentContext) -> AgentContext:
        """`ctx` with the day's `QuantInputs`: as given (checked: type and day), else built
        once here from the view with no risk model (module docstring)."""
        if ctx.inputs.get("quant") is not None:
            quant_inputs(ctx)
            return ctx
        built = build_quant_inputs(
            ctx.view, reasons={"risk_model": NOT_GIVEN, "factor_returns": NOT_GIVEN}
        )
        return dataclasses.replace(ctx, inputs={**ctx.inputs, "quant": built})

    def _summary(self, ctx: AgentContext) -> QuantSummary:
        return quant_summary(ctx.view, quant_inputs(ctx), self.symbol(ctx))

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return prefetch(ctx.view, quant_inputs(ctx), self.symbol(ctx))

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        symbol = self.symbol(ctx)
        settings = self._options(ctx)
        return {
            "symbol": symbol,
            "memories": ctx.recall(self.name, MEMORY_QUERY.format(symbol=symbol), symbol=symbol),
            "summary_id": self._summary(ctx).item.id,
            "full_score": f"{settings.full_score_return * 100:g}%",
            "min_signal": f"{settings.min_signal:.2f}",
            "no_alpha_cap": f"{settings.no_alpha_confidence_cap:g}",
        }

    def check_output(self, ctx: AgentContext, output: AnalystReport) -> Sequence[str]:
        symbol = self.symbol(ctx)
        problems = []
        if output.ticker != symbol:
            problems.append(f"ticker must be {symbol}, not {output.ticker}")
        if output.as_of != ctx.day:
            problems.append(f"as_of must be {ctx.day.isoformat()}, not {output.as_of.isoformat()}")
        if output.analyst != self.name:
            problems.append(f'analyst must be "{self.name}", not "{output.analyst}"')
        missing = checks.missing_sections(output.summary, SECTIONS)
        if missing:
            problems.append(
                "the summary needs these sections, in order, each starting a line with its "
                "label and a colon: " + ", ".join(f'"{m}:"' for m in missing)
            )
        uncited = checks.uncited_numbers(output.summary)
        for i, risk in enumerate(output.risks):
            uncited += [f"risks[{i}]: {s}" for s in checks.uncited_numbers(risk)]
        if uncited:
            problems.append(
                "every sentence that states a number needs an [E:<id>] tag of its evidence; "
                f"these have none: {checks.quote(uncited)}"
            )
        summary = self._summary(ctx)
        problems += signal_problems(output.signals, summary)
        cap = self._options(ctx).no_alpha_confidence_cap
        if summary.no_alpha and output.confidence > cap:
            problems.append(
                f"no alpha model scores {symbol} with a confidence above 0.00, so the "
                f"confidence must be at most {cap:g}, "
                f"not {output.confidence:g}"
            )
        return problems

    def check_evidence(
        self, ctx: AgentContext, output: AnalystReport, evidence: EvidenceLedger
    ) -> Sequence[str]:
        texts = {item.id: item.text for item in evidence.items}
        return exact_number_problems(output.summary, output.risks, texts)

    def finalize_with_evidence(
        self, ctx: AgentContext, output: AnalystReport, evidence: EvidenceLedger
    ) -> AnalystReport:
        """The enforcement (module docstring): every report that leaves the agent writes only
        the tools' numbers and carries the deterministic signals."""
        summary = self._summary(ctx)
        texts = {item.id: item.text for item in evidence.items}
        update: dict[str, Any] = {"signals": summary.signals}
        if misstated_numbers(output.summary, texts):
            update["summary"] = fallback_summary(self.gather(ctx))
        risks = tuple(r for r in output.risks if not misstated_numbers(r, texts))
        if risks != output.risks:
            update["risks"] = risks
        cap = self._options(ctx).no_alpha_confidence_cap
        if summary.no_alpha and output.confidence > cap:
            update["confidence"] = cap
        return output.model_copy(update=update)


__all__ = [
    "MEMORY_QUERY",
    "NOT_GIVEN",
    "SECTIONS",
    "QuantAnalyst",
    "exact_number_problems",
    "fallback_summary",
    "misstated_numbers",
    "quant_registry",
    "signal_problems",
    "signed_numbers",
]
