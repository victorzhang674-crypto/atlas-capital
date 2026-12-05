"""Stage 34: the quant analyst. The exact-number validator (the brief's acceptance criterion:
"numbers in the output match the tool numbers exactly"), the signal check against the
deterministic summary, and the agent end to end with FakeLLM (golden prompt, inputs, repairs
and the enforcement in `finalize`).

The brief's Verify command runs this file.
"""

import os
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from quant_world import AS_OF, CONFIG, QuantWorld, pairs_table

from atlas.agents.context import AgentContext
from atlas.agents.research import QuantAnalyst, quant_registry
from atlas.agents.research.checks import missing_sections, uncited_numbers
from atlas.agents.research.quant import (
    MEMORY_QUERY,
    NOT_GIVEN,
    SECTIONS,
    exact_number_problems,
    fallback_summary,
    misstated_numbers,
    signal_problems,
    signed_numbers,
)
from atlas.agents.tools import quant_tools as qt
from atlas.agents.tools.dataview_tools import default_tools
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types.research import AnalystReport, Direction, Evidence, Signal
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.providers.fake import FakeReply
from atlas.llm.schemas import ProviderRequest, ToolCall
from atlas.quant.agent_inputs import QuantInputs, load_quant_inputs

QuantSummary = qt.QuantSummary

# --- signed numbers -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("score +0.53, then -1.20 and \u22120.40", ["0.53", "-1.20", "-0.40"]),
        ("rank 3 of 24 (percentile 87.5%)", ["3", "24", "87.5"]),
        ("composite z-score -0.53", ["-0.53"]),
        ("cut to [-1, 1]", ["-1", "1"]),
        ("a drift (-0.40) and (+2)", ["-0.40", "2"]),
        ("momentum_12_1 and 12-1 and x-1 and a+5", ["12", "1", "12", "1", "1", "5"]),
        ("1,234.5 and -1,234", ["1234.5", "-1234"]),
        ("on 2024-02-29 the CAR was -3.00%", ["-3.00"]),
        ("tagged [E:qalpha:UPP:2024-03-01:pead] and [E:qpair:A1:2024-03-01:B2]", []),
        ("no numbers here", []),
        ("-0.00 and +0.00", ["0.00", "0.00"]),
    ],
)
def test_signed_numbers(text: str, expected: list[str]) -> None:
    assert signed_numbers(text) == [Decimal(e) for e in expected]


def test_a_sign_belongs_to_a_number_only_right_before_it() -> None:
    assert signed_numbers("- 5 and + 3") == [Decimal(5), Decimal(3)]
    assert signed_numbers("-.5") == [Decimal(5)]


def test_signs_at_the_edges_of_the_text() -> None:
    """Mutation survivors (`_signed` 14-27): a sign at position 0, a number at position 2 after
    a letter, and a text that ends in a dash (no wrap-around to the text's last characters)."""
    assert signed_numbers("-1.5 at the start") == [Decimal("-1.5")]
    assert signed_numbers("x-5 and 7") == [Decimal(5), Decimal(7)]
    assert signed_numbers("5 then a dash -") == [Decimal(5)]
    assert signed_numbers("1 at the start, then a dash -x") == [Decimal(1)]


def test_a_sign_right_after_a_tag_or_a_date_is_kept() -> None:
    """A tag or an ISO date is cut out as a space, so a sign written right after it is still
    the number's sign (not taken as following a letter or a digit)."""
    assert signed_numbers("[E:qa]-0.53") == [Decimal("-0.53")]
    assert signed_numbers("2024-02-26\u22123.00") == [Decimal("-3.00")]
    assert signed_numbers("on 2024-02-26-3 x") == [Decimal(-3)]


# --- misstated numbers ------------------------------------------------------------------------

EVIDENCE = {
    "qa": "composite z-score -0.53, expected residual return +5.73% a year, confidence 0.50.",
    "qb": "CAR -3.00%, 4 sessions before the decision; window ended 2024-02-26.",
    "qc": "factor share of variance 41.3%; momentum +16.3%.",
}


@pytest.mark.parametrize(
    "sentence",
    [
        "The composite z-score is -0.53 [E:qa].",
        "Expected return +5.73% a year at confidence 0.50 [E:qa].",
        "Expected return 5.73% a year [E:qa].",  # unsigned for a positive number
        "Confidence 0.5 [E:qa].",  # the same value written with fewer zeros
        "CAR \u22123.00% three sessions back [E:qb].",  # the Unicode minus (U+2212)
        "The 2024 reaction [E:qb].",  # a date's year
        "The window ended 2024-02-26 [E:qb].",  # an ISO date is not a number
        "Momentum +16.3% of a 41.3% factor share, CAR -3.00% [E:qc] [E:qb].",
        "No numbers, just words [E:qa].",
    ],
)
def test_exact_numbers_pass(sentence: str) -> None:
    assert misstated_numbers(sentence, EVIDENCE) == []


@pytest.mark.parametrize(
    "sentence",
    [
        "Expected return +5.7% a year [E:qa].",  # rounded
        "Expected return +5.8% a year [E:qa].",  # rounded up
        "The composite z-score is +0.53 [E:qa].",  # sign flipped
        "The composite z-score is 0.53 [E:qa].",  # unsigned for a negative number
        "CAR 3.00% [E:qb].",  # unsigned for a negative number
        "Factor share 41.3% [E:qa].",  # another item's number
        "The reaction of 26 February [E:qb].",  # a date's day is not stated as a number
        "Confidence 0.50 and 2 more [E:qa].",  # one number the item does not state
        "Expected return of 6% [E:unknown].",  # an unknown tag holds nothing
        "Expected return of 6% a year.",  # no tag at all
    ],
)
def test_misstated_numbers_are_found(sentence: str) -> None:
    assert misstated_numbers(sentence, EVIDENCE) == [sentence]


def test_tagged_only_leaves_untagged_sentences_to_the_other_checks() -> None:
    text = "Expected return of 6% a year. Return 6% [E:unknown]. Return +5.7% [E:qa]."
    assert misstated_numbers(text, EVIDENCE, tagged_only=True) == ["Return +5.7% [E:qa]."]
    assert misstated_numbers(text, EVIDENCE) == [
        "Expected return of 6% a year.",
        "Return 6% [E:unknown].",
        "Return +5.7% [E:qa].",
    ]


def test_a_long_sentence_still_names_its_unstated_numbers() -> None:
    long = "Expected return " + "and so on " * 20 + "of -0.53 and +2.5 [E:qa]."
    (text,) = exact_number_problems(long, (), EVIDENCE)
    assert f'"{long[:120]}" (not stated: 2.5)' in text


def test_at_most_five_sentences_are_listed() -> None:
    summary = " ".join(f"Return {n}.5 [E:qa]." for n in range(1, 8))  # 0.5 = 0.50: stated
    (text,) = exact_number_problems(summary, (), EVIDENCE)
    assert text.count("(not stated:") == 5 and text.endswith(" and 2 more")


def test_each_sentence_is_held_to_its_own_tags() -> None:
    text = "Momentum +16.3% [E:qc]. Momentum +16.3% again [E:qa]."
    assert misstated_numbers(text, EVIDENCE) == ["Momentum +16.3% again [E:qa]."]


def test_exact_number_problems_text() -> None:
    assert exact_number_problems("Return +5.73% [E:qa].", ("CAR -3.00% [E:qb].",), EVIDENCE) == []
    problems = exact_number_problems(
        "Return +5.7% [E:qa]. Untagged 6%.",
        ("CAR -3.00% [E:qb].", "CAR 3% [E:qb]."),
        EVIDENCE,
    )
    assert len(problems) == 1
    text = problems[0]
    assert text.startswith("every number must be written exactly as an evidence item cited in")
    assert '"Return +5.7% [E:qa]." (not stated: 5.7)' in text
    assert '"risks[1]: CAR 3% [E:qb]." (not stated: 3)' in text
    assert "Untagged" not in text  # the uncited-number check reports it
    assert "with its sign" in text and "no rounding" in text


def test_the_listed_numbers_and_sentences_are_joined() -> None:
    """Mutation survivors (`_listed` 13, `exact_number_problems` 21 and 26): two unstated
    numbers of one sentence, two listed sentences, and exactly five sentences with no
    " and 0 more"."""
    (text,) = exact_number_problems("Return +5.7% and 0.4 [E:qa]. CAR 3% [E:qb].", (), EVIDENCE)
    assert text.endswith(
        'These sentences write a number their cited items do not state: "Return +5.7% and 0.4 '
        '[E:qa]." (not stated: 5.7, 0.4); "CAR 3% [E:qb]." (not stated: 3)'
    )
    five = " ".join(f"Return {n}.5 [E:qa]." for n in range(1, 6))
    (text,) = exact_number_problems(five, (), EVIDENCE)
    assert text.count("(not stated:") == 5
    assert text.endswith('"Return 5.5 [E:qa]." (not stated: 5.5)')


# --- the signals against the deterministic summary ---------------------------------------------

SID = "qsum:UPP:2024-03-01"


def deterministic(
    score: tuple[Direction, float] = (Direction.LONG, 0.43),
    factor: float = 0.41,
    crowd: float = 1.0,
) -> QuantSummary:
    signals = (
        Signal(name="quant_score", direction=score[0], strength=score[1], evidence_ids=(SID,)),
        Signal(
            name="factor_risk_notes", direction=Direction.FLAT, strength=factor, evidence_ids=(SID,)
        ),
        Signal(name="crowding_flag", direction=Direction.FLAT, strength=crowd, evidence_ids=(SID,)),
    )
    item = Evidence(
        id=SID, source="atlas", as_of=datetime(2024, 3, 1, 12, tzinfo=UTC), text="summary"
    )
    return QuantSummary(score[1], 0.0215, 0.413, crowd == 1.0, signals, item)


def copy(signal: Signal, **update: object) -> Signal:
    return signal.model_copy(update=update)


def test_signals_copied_from_the_summary_pass() -> None:
    summary = deterministic()
    assert signal_problems(summary.signals, summary) == []
    # Order does not matter, extra citations are fine, and the summary item must be cited.
    reordered = tuple(
        copy(s, evidence_ids=(*s.evidence_ids, "qalpha:UPP:2024-03-01:pead"))
        for s in reversed(summary.signals)
    )
    assert signal_problems(reordered, summary) == []


def test_missing_extra_and_repeated_signals() -> None:
    summary = deterministic()
    q, f, c = summary.signals
    names = "quant_score, factor_risk_notes, crowding_flag"
    for given in [(q, f), (q, f, c, copy(c, name="valuation")), (q, f, c, c)]:
        problems = signal_problems(given, summary)
        assert len(problems) == 1
        assert problems[0].startswith(f"signals must be exactly {names} (each once)")
    assert "got none" in signal_problems((), summary)[0]
    assert signal_problems((q, f), summary)[0].endswith("; got quant_score, factor_risk_notes")


def test_a_changed_direction_or_strength_is_a_problem() -> None:
    summary = deterministic()
    q, f, c = summary.signals
    problems = signal_problems((copy(q, direction=Direction.FLAT), f, c), summary)
    assert problems == [
        "signal quant_score must be LONG with strength 0.43, exactly as the deterministic "
        f"summary [E:{SID}] states, not FLAT with strength 0.43"
    ]
    problems = signal_problems((q, copy(f, strength=0.4), copy(c, strength=0.99)), summary)
    assert problems == [
        "signal factor_risk_notes must be FLAT with strength 0.41, exactly as the deterministic "
        f"summary [E:{SID}] states, not FLAT with strength 0.40",
        "signal crowding_flag must be FLAT with strength 1.00, exactly as the deterministic "
        f"summary [E:{SID}] states, not FLAT with strength 0.99",
    ]


def test_a_signal_must_cite_the_summary() -> None:
    summary = deterministic()
    q, f, c = summary.signals
    bare = copy(q, evidence_ids=("qalpha:UPP:2024-03-01:multifactor",))
    assert signal_problems((bare, f, c), summary) == [
        f"signal quant_score must cite the deterministic summary {SID} in its evidence_ids"
    ]


def test_a_short_score_is_checked_the_same_way() -> None:
    summary = deterministic(score=(Direction.SHORT, 1.0))
    q, f, c = summary.signals
    assert signal_problems(summary.signals, summary) == []
    assert signal_problems((copy(q, direction=Direction.LONG), f, c), summary) != []


# --- the agent end to end (FakeLLM) -------------------------------------------------------------

GOLDEN = Path(__file__).resolve().parent / "golden" / "quant_analyst_prompt.txt"
UPDATE = os.environ.get("ATLAS_UPDATE_GOLDEN") == "1"

AGENT = "quant_analyst"
STEP = (AGENT, "round-1")
REPAIR = (AGENT, "output_repair")
DAY = AS_OF.isoformat()
MF = f"qalpha:UPP:{DAY}:multifactor"
PEAD = f"qalpha:UPP:{DAY}:pead"
RISK = f"qrisk:UPP:{DAY}"
CROWD = f"qcrowd:UPP:{DAY}"
PAIR = f"qpair:UPP:{DAY}:M05"
QSUM = f"qsum:UPP:{DAY}"

GOOD_SUMMARY = "\n".join(
    [
        f"Alpha scores: The multi-factor composite z-score is +1.01, rank 3 of 23 scored names, "
        f"with an expected residual return of +0.67% a year [E:{MF}]. The latest earnings "
        f"reaction (CAR +5.00%) points to an expected abnormal drift of +5.70% a year at "
        f"confidence 0.95 [E:{PEAD}].",
        f"Factor exposures: Momentum (+2.00) and beta (+1.10) are the largest style exposures, "
        f"and the factor share of variance is 41.3% [E:{RISK}]. Momentum alone is +16.3% of "
        f"the variance [E:{RISK}].",
        f"Crowding: The momentum volatility ratio is 1.79 and UPP sits at percentile 100.0% of "
        f"momentum exposure, so the crowding flag is on [E:{CROWD}].",
        f"Pair relationships: UPP is the short leg of the M05~UPP pair, spread z-score -2.30 "
        f"[E:{PAIR}].",
        f"Bottom line: The quant_score is +0.79, LONG with strength 0.79 [E:{QSUM}]. Crowding "
        f"makes the long view fragile [E:{CROWD}].",
    ]
)
GOOD_RISKS = (
    f"Crowded momentum can unwind fast: the volatility ratio is 1.79 [E:{CROWD}].",
    f"The pair trade is short UPP against the long view [E:{PAIR}].",
)


@pytest.fixture(scope="module")
def inputs(qworld: QuantWorld) -> QuantInputs:
    base = load_quant_inputs(qworld.clean, qworld.view(), compute_pairs=False)
    return replace(base, pairs=pairs_table(), missing={})


def summary_of(qworld: QuantWorld, inputs: QuantInputs, symbol: str = "UPP") -> qt.QuantSummary:
    return qt.quant_summary(qworld.view(), inputs, symbol)


def report(
    signals: tuple[Signal, ...],
    *,
    summary: str = GOOD_SUMMARY,
    risks: tuple[str, ...] = GOOD_RISKS,
    symbol: str = "UPP",
    ticker: str | None = None,
    as_of: date = AS_OF,
    analyst: str = AGENT,
    confidence: float = 0.6,
) -> AnalystReport:
    return AnalystReport(
        ticker=ticker or symbol,
        as_of=as_of,
        analyst=analyst,
        summary=summary,
        signals=signals,
        risks=risks,
        confidence=confidence,
    )


def agent(fake: FakeLLM, config: AtlasConfig = CONFIG, **kw: object) -> QuantAnalyst:
    return QuantAnalyst(LLMGateway(fake, config), config=config, traces=TraceStore(), **kw)  # type: ignore[arg-type]


def ctx(
    qworld: QuantWorld, inputs: QuantInputs | None, symbol: str = "UPP", **extra: object
) -> AgentContext:
    given: dict[str, object] = {"symbol": symbol, **extra}
    if inputs is not None:
        given["quant"] = inputs
    return AgentContext(qworld.view(), inputs=given)


def user_text(request: ProviderRequest) -> str:
    return request.messages[1].content


@pytest.fixture(scope="module")
def good(qworld: QuantWorld, inputs: QuantInputs) -> AnalystReport:
    return report(summary_of(qworld, inputs).signals)


# --- the prompt -------------------------------------------------------------------------------


def test_the_prompt_matches_the_golden_file(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    fake = FakeLLM({STEP: good})
    agent(fake).run(ctx(qworld, inputs))
    system, user = fake.calls[0].messages[0].content, fake.calls[0].messages[1].content
    text = f"=== system ===\n{system}\n=== user ===\n{user}\n"
    if UPDATE:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_the_prompt_holds_every_prefetched_item_and_the_rules(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    fake = FakeLLM({STEP: good})
    out = agent(fake).run(ctx(qworld, inputs))
    user = user_text(fake.calls[0])
    assert out.trace.evidence_ids == (MF, PEAD, RISK, CROWD, PAIR, QSUM)
    for evidence_id in out.trace.evidence_ids:
        assert f"[E:{evidence_id}]" in user
    system = fake.calls[0].messages[0].content
    for label in SECTIONS:
        assert f'"{label}:"' in system
    assert f"[E:{QSUM}]" in system  # the signals are copied from the summary item
    assert "at most 0.3" in system  # no_alpha_confidence_cap
    assert "Today is 2024-03-01." in system
    assert 'ticker "UPP", as_of "2024-03-01", analyst "quant_analyst"' in user
    assert fake.calls[0].schema is AnalystReport


def test_the_four_tools_are_offered_and_versioned(qworld: QuantWorld, inputs: QuantInputs) -> None:
    fake = FakeLLM({})
    analyst = agent(fake)
    names = [t.name for t in qt.QUANT_TOOLS]
    assert QuantAnalyst.tools == tuple(names)
    assert names == [
        "get_alpha_scores",
        "get_factor_exposures",
        "get_crowding",
        "get_pair_relationships",
    ]
    for name in names:
        assert f"{name}@v" in analyst.prompt_version
    assert analyst.prompt_version == (
        "quant_analyst.j2@v2|get_alpha_scores@v2,get_crowding@v2,get_factor_exposures@v1,"
        "get_pair_relationships@v1"
    )


def test_the_registry_holds_the_default_and_the_quant_tools() -> None:
    names = set(quant_registry().names)
    assert names == {t.name for t in default_tools().tools} | {t.name for t in qt.QUANT_TOOLS}
    custom = quant_registry()
    assert agent(FakeLLM({}), tool_registry=custom)._registry is custom
    assert agent(FakeLLM({}))._registry is not custom


def test_the_symbol_is_normalised_and_required(qworld: QuantWorld, inputs: QuantInputs) -> None:
    assert QuantAnalyst.symbol(ctx(qworld, inputs, symbol=" upp ")) == "UPP"
    for bad in ("", "  ", None, 5):
        with pytest.raises(ConfigError) as error:
            QuantAnalyst.symbol(AgentContext(qworld.view(), inputs={"symbol": bad}))
        assert str(error.value) == "quant_analyst needs inputs['symbol'] (a ticker)"


# --- a good report and the repairs ------------------------------------------------------------


def test_a_report_with_the_tools_numbers_is_ok_and_kept(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    out = agent(FakeLLM({STEP: good})).run(ctx(qworld, inputs))
    assert out.trace.status == "ok" and not out.low_quality and out.problems == ()
    assert out.output == good
    assert len(out.trace.evidence_ids) == 6 and out.trace.llm_calls == 1


def test_a_changed_number_gets_a_repair_turn_and_passes_when_fixed(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    rounded = good.model_copy(
        update={"risks": (GOOD_RISKS[0].replace("1.79", "1.8"), GOOD_RISKS[1])}
    )
    fake = FakeLLM({STEP: rounded, REPAIR: good})
    out = agent(fake).run(ctx(qworld, inputs))
    assert out.trace.status == "ok" and out.output == good
    repair = fake.calls[1].messages[-1].content
    assert "every number must be written exactly" in repair
    assert '"risks[0]: Crowded momentum can unwind fast: the volatility ratio is 1.8 [E:' in repair


def test_an_unrepaired_number_is_low_quality_and_the_summary_falls_back(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    flipped = good.model_copy(
        update={
            "summary": GOOD_SUMMARY.replace("-2.30", "2.30"),
            "risks": (GOOD_RISKS[0].replace("1.79", "1.8"), GOOD_RISKS[1], "Momentum is 20% up."),
            "confidence": 0.9,
        }
    )
    fake = FakeLLM({STEP: flipped, REPAIR: flipped})
    out = agent(fake).run(ctx(qworld, inputs))
    assert out.low_quality and out.trace.status == "low_quality"
    evidence = qt.prefetch(qworld.view(), inputs, "UPP")
    assert out.output.summary == fallback_summary(evidence)
    assert out.output.risks == (GOOD_RISKS[1],)  # the two with a number not stated are dropped
    assert out.output.signals == summary_of(qworld, inputs).signals
    assert out.output.confidence == CONFIG.agents.low_quality_confidence_cap
    texts = {e.id: e.text for e in evidence}
    assert misstated_numbers(out.output.summary, texts) == []


def test_a_good_summary_is_kept_when_only_a_risk_is_wrong(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    bad_risk = good.model_copy(update={"risks": (*GOOD_RISKS, f"Z-score 2.3 [E:{PAIR}].")})
    out = agent(FakeLLM({STEP: bad_risk, REPAIR: bad_risk})).run(ctx(qworld, inputs))
    assert out.trace.status == "low_quality"
    assert out.output.summary == GOOD_SUMMARY and out.output.risks == GOOD_RISKS


def test_changed_signals_are_repaired_then_replaced_by_the_deterministic_ones(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    q, f, c = good.signals
    wrong = good.model_copy(
        update={
            "signals": (
                q.model_copy(update={"strength": 0.8}),
                f,
                c.model_copy(update={"evidence_ids": (CROWD,)}),
            )
        }
    )
    fake = FakeLLM({STEP: wrong, REPAIR: wrong})
    out = agent(fake).run(ctx(qworld, inputs))
    repair = fake.calls[1].messages[-1].content
    assert "signal quant_score must be LONG with strength 0.79" in repair
    assert f"signal crowding_flag must cite the deterministic summary {QSUM}" in repair
    assert out.trace.status == "low_quality"
    assert out.output.signals == good.signals
    assert out.output.summary == GOOD_SUMMARY  # the summary's numbers were right


def test_every_report_that_leaves_the_agent_states_only_the_tools_numbers(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    """The brief's criterion, enforced: whatever the model answers (rounded, sign-flipped,
    untagged or invented numbers; wrong signals), the report that leaves the agent writes only
    numbers its cited items state, and its signals are the deterministic ones."""
    evidence = qt.prefetch(qworld.view(), inputs, "UPP")
    texts = {e.id: e.text for e in evidence}
    q, f, c = good.signals
    variants = [
        good.model_copy(update={"summary": GOOD_SUMMARY.replace("+1.01", "+1.0")}),
        good.model_copy(update={"summary": GOOD_SUMMARY.replace("+5.70%", "-5.70%")}),
        good.model_copy(update={"summary": GOOD_SUMMARY + "\nAn extra 12% upside."}),
        good.model_copy(update={"summary": GOOD_SUMMARY.replace(f"[E:{RISK}]", "[E:nope]")}),
        good.model_copy(update={"risks": ("A 30% drawdown [E:qsum:UPP:2024-03-01].",)}),
        good.model_copy(
            update={"signals": (q.model_copy(update={"direction": Direction.SHORT}), f, c)}
        ),
        good.model_copy(update={"signals": (q, f)}),
    ]
    for variant in variants:
        out = agent(
            FakeLLM({STEP: variant, (AGENT, "evidence_repair"): variant, REPAIR: variant})
        ).run(ctx(qworld, inputs))
        assert out.trace.status == "low_quality"
        final = out.output
        assert misstated_numbers(final.summary, texts) == []
        for risk in final.risks:
            assert misstated_numbers(risk, texts) == []
        assert final.signals == good.signals
        assert missing_sections(final.summary, SECTIONS) == []


# --- the fallback summary ---------------------------------------------------------------------


@pytest.mark.parametrize("symbol", ["UPP", "DWN", "M01", "SPY"])
def test_the_fallback_summary_passes_every_check(
    qworld: QuantWorld, inputs: QuantInputs, symbol: str
) -> None:
    evidence = qt.prefetch(qworld.view(), inputs, symbol)
    text = fallback_summary(evidence)
    texts = {e.id: e.text for e in evidence}
    assert missing_sections(text, SECTIONS) == []
    assert uncited_numbers(text) == []
    assert misstated_numbers(text, texts) == []
    for item in evidence:
        assert f"[E:{item.id}]" in text
    assert text.splitlines()[0].startswith("Alpha scores: Multi-factor alpha of ")


def test_the_fallback_summary_leaves_out_items_of_other_tools(qworld: QuantWorld) -> None:
    """An item no quant section owns (a DataView tool's, say) is not in the fallback (audit
    coverage)."""
    when = datetime(2024, 2, 29, 21, 0, tzinfo=UTC)
    quant = Evidence(id=f"qsum:UPP:{AS_OF}", source="atlas", as_of=when, text="Score +0.95.")
    other = Evidence(id=f"price:UPP:{AS_OF}", source="atlas", as_of=when, text="Close 101.5.")
    text = fallback_summary([quant, other])
    assert "101.5" not in text
    assert text.endswith(f"Bottom line: Score +0.95 [E:qsum:UPP:{AS_OF}].")


def test_the_fallback_tags_each_sentence_at_its_end() -> None:
    """Mutation survivors (`_tagged` 1 and 4, `fallback_summary` 11): the space before a final
    period goes, a closing X is kept (only periods are stripped), and an item's sentences are
    joined by one space."""
    when = datetime(2024, 2, 29, 21, 0, tzinfo=UTC)
    sid = f"qsum:UPP:{AS_OF}"
    item = Evidence(id=sid, source="atlas", as_of=when, text="Score +0.95 . Partner FDX.")
    assert fallback_summary([item]).splitlines()[-1] == (
        f"Bottom line: Score +0.95 [E:{sid}]. Partner FDX [E:{sid}]."
    )


def test_the_fallback_summary_by_section(qworld: QuantWorld, inputs: QuantInputs) -> None:
    evidence = qt.prefetch(qworld.view(), inputs, "M01")
    lines = fallback_summary(evidence).splitlines()
    assert [line.split(":")[0] for line in lines] == list(SECTIONS)
    gap = f"gap:M01:{DAY}:get_factor_exposures"
    assert lines[1] == (
        "Factor exposures: get_factor_exposures could not be computed for M01: M01 is not in the "
        f"risk model of 2024-02-29 (dropped: exposures) [E:{gap}]."
    )
    assert lines[3] == (
        f"Pair relationships: M01 is in none of the 1 pairs selected at the {DAY} decision "
        f"[E:qpair:M01:{DAY}:none]."
    )


# --- the inputs -------------------------------------------------------------------------------


def test_given_inputs_are_used(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    out = agent(FakeLLM({STEP: good})).run(ctx(qworld, inputs))
    assert RISK in out.trace.evidence_ids and PAIR in out.trace.evidence_ids


def test_without_inputs_they_are_built_from_the_view_without_a_risk_model(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    bare = report(())  # its summary cites the qrisk/qcrowd items this run does not show
    fake = FakeLLM({STEP: bare, (AGENT, "evidence_repair"): bare})
    out = agent(fake).run(ctx(qworld, None))
    user = user_text(fake.calls[0])
    gap = f"gap:UPP:{DAY}:get_factor_exposures"
    assert gap in out.trace.evidence_ids and f"gap:UPP:{DAY}:get_crowding" in out.trace.evidence_ids
    assert f"no risk model ({NOT_GIVEN})" in user
    assert MF in out.trace.evidence_ids and RISK not in out.trace.evidence_ids
    # the pairs follow agents.quant.compute_pairs (true by default): computed from the view
    assert any(i.startswith("qpair:UPP:") for i in out.trace.evidence_ids)
    # the deterministic signals of the built inputs: no factor risk, crowding unknown
    signals = {s.name: s for s in out.output.signals}
    assert signals["factor_risk_notes"].strength == 0.0
    assert signals["crowding_flag"].evidence_ids == (QSUM, f"gap:UPP:{DAY}:get_crowding")


def test_built_inputs_say_why_the_stores_are_missing(qworld: QuantWorld) -> None:
    """Mutation survivors (`prepare` 13/14): both stored pieces carry the reason."""
    prepared = agent(FakeLLM({})).prepare(ctx(qworld, None))
    built = prepared.inputs["quant"]
    assert isinstance(built, QuantInputs)
    assert built.missing["risk_model"] == NOT_GIVEN
    assert built.missing["factor_returns"] == NOT_GIVEN


def test_built_inputs_are_made_once_and_reach_the_tools(qworld: QuantWorld) -> None:
    """A peer call without given inputs reads the run's built `QuantInputs` (no ConfigError)."""
    call = ToolCall(id="t1", name="get_alpha_scores", arguments={"symbol": "DWN"})
    bare = report(())
    fake = FakeLLM(
        {
            STEP: FakeReply(tool_calls=(call,)),
            (AGENT, "round-2"): bare,
            (AGENT, "evidence_repair"): bare,
        }
    )
    out = agent(fake).run(ctx(qworld, None))
    assert [(c.name, c.error) for c in out.trace.tool_calls] == [("get_alpha_scores", None)]
    assert f"qalpha:DWN:{DAY}:multifactor" in out.trace.evidence_ids


@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("not inputs", r"inputs\['quant'\] must be a QuantInputs, not str"),
        ("other day", r"quant inputs are of 2024-02-29, not of the decision day 2024-03-01"),
    ],
)
def test_wrong_inputs_fail_before_any_llm_call(
    qworld: QuantWorld, inputs: QuantInputs, value: str, match: str
) -> None:
    given: object = (
        value
        if value == "not inputs"
        else replace(inputs, as_of=date(2024, 2, 29), risk_model=None, factor_returns=None)
    )
    fake = FakeLLM({})
    analyst = agent(fake)
    with pytest.raises(ConfigError, match=match):
        analyst.run(AgentContext(qworld.view(), inputs={"symbol": "UPP", "quant": given}))
    assert fake.calls == []
    (trace,) = analyst.traces.traces()
    assert trace.status == "failed"


# --- no alpha, failures, peers and memory -----------------------------------------------------


def no_alpha_report(qworld: QuantWorld, inputs: QuantInputs, confidence: float) -> AnalystReport:
    s = summary_of(qworld, inputs, "SPY")
    sid = f"qsum:SPY:{DAY}"
    summary = "\n".join(
        [
            f"Alpha scores: No alpha model scores SPY [E:{sid}].",
            "Factor exposures: SPY is not in the risk model "
            f"[E:gap:SPY:{DAY}:get_factor_exposures].",
            f"Crowding: Crowding is unknown [E:gap:SPY:{DAY}:get_crowding].",
            f"Pair relationships: SPY is in no pair [E:qpair:SPY:{DAY}:none].",
            f"Bottom line: The quant models say nothing about SPY [E:{sid}].",
        ]
    )
    return report(s.signals, summary=summary, risks=(), symbol="SPY", confidence=confidence)


def test_a_name_no_alpha_model_scores_keeps_a_low_confidence(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    assert summary_of(qworld, inputs, "SPY").no_alpha
    good_one = no_alpha_report(qworld, inputs, 0.3)
    out = agent(FakeLLM({STEP: good_one})).run(ctx(qworld, inputs, symbol="SPY"))
    assert out.trace.status == "ok" and out.output == good_one


def test_a_high_confidence_without_alpha_is_repaired_then_capped(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    high = no_alpha_report(qworld, inputs, 0.8)
    cfg = AtlasConfig.model_validate(
        {
            **CONFIG.model_dump(),
            "agents": {
                **CONFIG.agents.model_dump(),
                "low_quality_confidence_cap": 0.5,
                "quant": {**CONFIG.agents.quant.model_dump(), "no_alpha_confidence_cap": 0.2},
            },
        }
    )
    fake = FakeLLM({STEP: high, REPAIR: high})
    out = agent(fake, cfg).run(
        AgentContext(qworld.view(config=cfg), inputs={"symbol": "SPY", "quant": inputs})
    )
    repair = fake.calls[1].messages[-1].content
    assert (
        "no alpha model scores SPY with a confidence above 0.00, so the confidence must be "
        "at most 0.2, not 0.8" in repair
    )
    assert out.trace.status == "low_quality" and out.output.confidence == 0.2


def test_the_report_must_name_its_stock_day_and_analyst(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    wrong = good.model_copy(update={"ticker": "DWN", "as_of": date(2024, 2, 29), "analyst": "x"})
    fake = FakeLLM({STEP: wrong, REPAIR: good})
    out = agent(fake).run(ctx(qworld, inputs))
    repair = fake.calls[1].messages[-1].content
    assert "ticker must be UPP, not DWN" in repair
    assert "as_of must be 2024-03-01, not 2024-02-29" in repair
    assert 'analyst must be "quant_analyst", not "x"' in repair
    assert out.trace.status == "ok"


def test_sections_and_untagged_numbers_are_checked(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    bad = good.model_copy(
        update={
            "summary": GOOD_SUMMARY.replace("Crowding:", "Crowd:").replace(
                "Factor exposures:", "Factors:"
            ),
            "risks": ("Momentum volatility ratio 1.79.",),
        }
    )
    fake = FakeLLM({STEP: bad, REPAIR: good})
    agent(fake).run(ctx(qworld, inputs))
    repair = fake.calls[1].messages[-1].content
    assert (
        "the summary needs these sections, in order, each starting a line with its label and a "
        'colon: "Factor exposures:", "Crowding:"' in repair
    )
    assert 'these have none: "risks[0]: Momentum volatility ratio 1.79."' in repair


def test_a_blocked_symbol_fails_the_run_with_a_failed_trace(
    qworld: QuantWorld, inputs: QuantInputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DataView, "blocked", property(lambda self: frozenset({"UPP"})))
    fake = FakeLLM({})
    analyst = agent(fake)
    with pytest.raises(DataError, match="blocked"):
        analyst.run(ctx(qworld, inputs))
    assert fake.calls == []
    (trace,) = analyst.traces.traces()
    assert trace.status == "failed" and "blocked" in (trace.error or "")


def test_an_unknown_symbol_fails_the_run(qworld: QuantWorld, inputs: QuantInputs) -> None:
    fake = FakeLLM({})
    with pytest.raises(DataError):
        agent(fake).run(ctx(qworld, inputs, symbol="ZZZZ"))
    assert fake.calls == []


def test_the_model_may_compare_with_a_peer(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    call = ToolCall(id="t1", name="get_crowding", arguments={"symbol": "DWN"})
    peer = f"qcrowd:DWN:{DAY}"
    compared = good.model_copy(
        update={"risks": (*GOOD_RISKS, f"DWN is not crowded: percentile 4.3% [E:{peer}].")}
    )
    fake = FakeLLM({STEP: FakeReply(tool_calls=(call,)), (AGENT, "round-2"): compared})
    out = agent(fake).run(ctx(qworld, inputs))
    assert out.trace.status == "ok" and peer in out.trace.evidence_ids
    assert out.output == compared


def test_memories_are_asked_for_this_agent_symbol_and_query(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    seen: list[tuple[object, ...]] = []

    class Spy(AgentContext):
        def recall(self, agent: str, query: str, **kw: object) -> object:  # type: ignore[override]
            seen.append((agent, query, kw.get("symbol")))
            return super().recall(agent, query, **kw)  # type: ignore[arg-type]

    fake = FakeLLM({STEP: good})
    agent(fake).run(Spy(qworld.view(), inputs={"symbol": "UPP", "quant": inputs}))
    assert seen == [(AGENT, MEMORY_QUERY.format(symbol="UPP"), "UPP")]
    assert "(no memories)" in user_text(fake.calls[0])


# --- the recorded live run --------------------------------------------------------------------


def test_the_recorded_aapl_run_replays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brief acceptance on a real answer: the recorded DeepSeek report of AAPL as of 2024-05-01
    states only the tools' numbers, exactly (status ok, no misstated number, the model's own
    summary rather than the fallback, the deterministic signals), and it replays offline from
    the cache: no main lake, no key, no provider call."""
    from recorded import recorded_run, replay_config, replay_lake
    from recorded_quant import AS_OF as DAY
    from recorded_quant import FIXTURE, SYMBOL, recorded_inputs

    from atlas.llm import build_gateway
    from atlas.llm.providers.offline import OfflineProvider

    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    lake = replay_lake(tmp_path, FIXTURE)
    config = replay_config(lake.root)
    gateway = build_gateway(config, lake=lake)
    assert isinstance(gateway.provider, OfflineProvider)
    agent = QuantAnalyst(gateway, config=config, traces=TraceStore())
    given = recorded_inputs()
    view = DataView(lake, DAY, config)
    out = agent.run(AgentContext(view, inputs={"symbol": SYMBOL, "quant": given}))
    run = recorded_run(FIXTURE)
    expected = AnalystReport.model_validate_json((FIXTURE / "expected_report.json").read_text())
    assert out.output == expected
    assert agent.prompt_version == run["prompt_version"]
    assert out.trace.llm_calls == out.trace.cache_hits == run["llm_calls"]
    assert out.trace.cost_usd == 0.0
    assert out.trace.status == run["status"] == "ok"
    assert out.problems == () and out.citations.ok
    assert set(out.citations.cited) <= set(out.trace.evidence_ids)
    evidence = {e.id: e.text for e in out.evidence}
    assert misstated_numbers(out.output.summary, evidence) == []
    assert all(misstated_numbers(risk, evidence) == [] for risk in out.output.risks)
    assert uncited_numbers(out.output.summary) == []
    assert missing_sections(out.output.summary, SECTIONS) == []
    shown = qt.prefetch(view, given, SYMBOL)
    assert out.output.summary != fallback_summary(shown)
    summary = qt.quant_summary(view, given, SYMBOL)
    assert out.output.signals == summary.signals
    assert signal_problems(out.output.signals, summary) == []
    assert (out.output.ticker, out.output.as_of, out.output.analyst) == (
        SYMBOL,
        DAY,
        "quant_analyst",
    )


@pytest.mark.parametrize(
    "claim",
    [
        "Hedge ratio 0.50 [E:pair].",
        "Percentile 25 [E:pair].",
        "Percentile 0.25 [E:pair].",
        "Expected residual return +25% [E:pair].",
    ],
)
def test_exact_number_requires_a_matching_quant_metric_and_unit(claim: str) -> None:
    evidence = {
        "pair": "Hedge ratio 0.25; Hurst exponent 0.50; percentile 25%; "
        "expected residual return +2%."
    }
    assert misstated_numbers(claim, evidence) == [claim]
    assert misstated_numbers("Hedge ratio is 0.25 and percentile 25% [E:pair].", evidence) == []


def test_fallback_returns_the_evidence_it_actually_cites(
    qworld: QuantWorld, inputs: QuantInputs, good: AnalystReport
) -> None:
    from atlas.agents.evidence import check_citations

    invalid = good.model_copy(update={"summary": "Unsupported figure 987.65.", "risks": ()})
    result = agent(FakeLLM({STEP: invalid, REPAIR: invalid})).run(ctx(qworld, inputs))

    assert result.low_quality
    ids = tuple(item.id for item in result.evidence)
    final_citations = check_citations(result.output, ids)
    assert final_citations.ok
    assert ids == final_citations.cited == result.trace.cited_ids


def test_a_value_stated_only_for_an_unrelated_metric_cannot_support_a_claim() -> None:
    claim = "Hedge ratio 0.50 [E:pair]."
    assert misstated_numbers(claim, {"pair": "Hurst exponent 0.50."}) == [claim]
    assert misstated_numbers(claim, {"pair": "The ratio of the two legs is 0.50."}) == []


def test_label_check_preserves_a_number_supported_by_an_unlabelled_source() -> None:
    claim = "Hedge ratio 0.50 [E:old] [E:new]."
    evidence = {"old": "Earlier hedge ratio 0.25.", "new": "The ratio of the two legs is 0.50."}
    assert misstated_numbers(claim, evidence) == []
