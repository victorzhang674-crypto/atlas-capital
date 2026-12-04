"""Stage 32: the sentiment analyst end to end with FakeLLM (golden prompt, schema, evidence
references, report checks and repairs, the anchoring validator and its enforcement, the
no-baseline path, the contrarian rule), and the recorded live AAPL run replayed offline.

The brief's Verify command runs this file. The brief's acceptance criterion, "the validator
enforces anchoring; tests pass offline", is `anchoring_problems` (the validator, in
`check_output`: a repair turn, then `low_quality`) and `finalize` (the enforcement: every report
that leaves the agent is anchored on the exact baseline).
"""

import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sentiment_world import (
    AS_OF,
    CAL,
    CONFIG,
    QUIET,
    SILENT,
    SOCIAL_CONFIG,
    STOCK,
    SentimentWorld,
    news_days,
    write_world,
)

from atlas.agents.context import AgentContext
from atlas.agents.research import SentimentAnalyst, sentiment_registry
from atlas.agents.research.checks import uncited_numbers
from atlas.agents.research.sentiment import (
    MEMORY_QUERY,
    SCORE_SLACK,
    SECTIONS,
    SIGNALS,
    anchoring_problems,
    contrarian_problems,
)
from atlas.agents.tools import sentiment_tools as st
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.types.research import Direction, ScoreDivergence, SentimentReport, Signal
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.providers.fake import FakeReply
from atlas.llm.schemas import ProviderRequest, ToolCall

GOLDEN = Path(__file__).resolve().parent / "golden" / "sentiment_analyst_prompt.txt"
UPDATE = os.environ.get("ATLAS_UPDATE_GOLDEN") == "1"

AGENT = "sentiment_analyst"
STEP = (AGENT, "round-1")
REPAIR = (AGENT, "output_repair")
DAY = AS_OF.isoformat()
LEVEL = f"sent:{STOCK}:{DAY}:level"
LEXS = f"lexs:{STOCK}:{DAY}"
TOP = "news:alpaca-a099"
"""AAA's article with the most weight (lexicon -1.00)."""
NEUTRAL_ARTICLE = "news:alpaca-a098"
"""AAA's article "... reports results" (lexicon 0.00)."""
QLEVEL = f"sent:{QUIET}:{DAY}:level"
BAND = 0.3


def base(sworld: SentimentWorld, symbol: str = STOCK) -> float:
    score = sworld.view().sentiment(symbol).score
    assert -1.0 < score < 1.0
    return score


def divergence(*ids: str, explanation: str | None = None) -> ScoreDivergence:
    text = explanation or "The articles about demand report steady results the word list misreads."
    return ScoreDivergence(explanation=text, evidence_ids=ids or (NEUTRAL_ARTICLE,))


def signals(
    level: Direction = Direction.SHORT,
    trend: Direction = Direction.SHORT,
    contrarian: Direction = Direction.LONG,
    ids: tuple[str, ...] = (LEVEL,),
) -> tuple[Signal, ...]:
    directions = dict(zip(SIGNALS, (level, trend, contrarian), strict=True))
    return tuple(
        Signal(name=n, direction=d, strength=0.5, evidence_ids=ids) for n, d in directions.items()
    )


def report(
    symbol: str = STOCK,
    *,
    summary: str | None = None,
    sigs: tuple[Signal, ...] | None = None,
    risks: tuple[str, ...] = ("Good news could turn the mood fast [E:news:alpaca-a099].",),
    score: float | None = -0.6,
    baseline_score: float | None = None,
    div: ScoreDivergence | None = None,
    ticker: str | None = None,
    as_of: date = AS_OF,
    analyst: str = AGENT,
    confidence: float = 0.7,
) -> SentimentReport:
    first = f"The baseline is -0.70 from 9 articles [E:{LEVEL}]."
    text = summary or "\n".join(
        f"{s}: {first if i == 0 else f'The mood is negative [E:{LEVEL}].'}"
        for i, s in enumerate(SECTIONS)
    )
    return SentimentReport(
        ticker=ticker or symbol,
        as_of=as_of,
        analyst=analyst,
        summary=text,
        signals=sigs or signals(),
        risks=risks,
        sentiment_score=score,
        baseline_score=baseline_score,
        divergence=div,
        confidence=confidence,
    )


def no_baseline_report(**kw: object) -> SentimentReport:
    """A good report on BBB: no article in the last 14 days, so no baseline."""
    lines = {
        "Level vs trend": f"There are no news articles about {QUIET} in the last 14 days, so "
        f"there is no baseline [E:{QLEVEL}].",
    }
    summary = "\n".join(f"{s}: {lines.get(s, f'Nothing to add [E:{QLEVEL}].')}" for s in SECTIONS)
    flat = signals(Direction.FLAT, Direction.FLAT, Direction.FLAT, ids=(QLEVEL,))
    values: dict[str, object] = {
        "symbol": QUIET,
        "summary": summary,
        "sigs": flat,
        "risks": (),
        "score": None,
        "confidence": 0.2,
    }
    return report(**{**values, **kw})  # type: ignore[arg-type]


def analyst(fake: FakeLLM, config: AtlasConfig = CONFIG, **kw: object) -> SentimentAnalyst:
    return SentimentAnalyst(LLMGateway(fake, config), config=config, traces=TraceStore(), **kw)  # type: ignore[arg-type]


def ctx(
    sworld: SentimentWorld,
    symbol: str = STOCK,
    *,
    day: date = AS_OF,
    config: AtlasConfig = CONFIG,
    **inputs: object,
) -> AgentContext:
    return AgentContext(sworld.view(day=day, config=config), inputs={"symbol": symbol, **inputs})


def user_text(request: ProviderRequest) -> str:
    return request.messages[1].content


def anchored(output: SentimentReport, baseline: float | None) -> SentimentReport:
    """`output` as `finalize` returns it when nothing needs enforcing."""
    return output.model_copy(update={"baseline_score": baseline})


# --- the prompt -------------------------------------------------------------------------------


def test_the_prompt_matches_the_golden_file(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    analyst(fake).run(ctx(sworld))
    system, user = fake.calls[0].messages[0].content, fake.calls[0].messages[1].content
    text = f"=== system ===\n{system}\n=== user ===\n{user}\n"
    if UPDATE:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_the_prompt_holds_every_prefetched_item_and_the_rules(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    out = analyst(fake).run(ctx(sworld))
    user = user_text(fake.calls[0])
    for evidence_id in out.trace.evidence_ids:
        assert f"[E:{evidence_id}]" in user
    prefixes = {i.split(":")[0] for i in out.trace.evidence_ids}
    assert prefixes == {"sent", "lexs", "news", "soc", "si"}
    system = fake.calls[0].messages[0].content
    for label in SECTIONS:
        assert f'"{label}:"' in system
    assert "within 0.3 of the baseline" in system and "at most 0.2" in system
    assert "at or above percentile 90" in system and "at or below percentile 10" in system
    assert "the last 90 sessions" in system and "in the last 14 days" in system
    assert "Today is 2024-06-03." in system
    assert 'ticker "AAA", as_of "2024-06-03", analyst "sentiment_analyst"' in user
    assert fake.calls[0].schema is SentimentReport


def test_the_three_tools_are_offered_and_versioned(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    agent = analyst(fake)
    agent.run(ctx(sworld))
    assert [t.name for t in fake.calls[0].tools or ()] == [
        "get_sentiment_series",
        "get_social_posts",
        "get_short_interest_proxy",
    ]
    assert agent.prompt_version == (
        "sentiment_analyst.j2@v1|get_sentiment_series@v1,get_short_interest_proxy@v1,"
        "get_social_posts@v1"
    )
    assert set(sentiment_registry().names) >= {"get_sentiment_series", "news", "price_history"}


def test_no_tool_description_hard_codes_a_setting() -> None:
    """Audit A2: the windows are settings (`agents.sentiment`), so a tool's description, sent
    to the model with every request, names none of their values (Stage 31's tools neither)."""
    for tool in st.SENTIMENT_TOOLS:
        assert not any(ch.isdigit() for ch in tool.description), tool.name


def test_the_symbol_is_normalised_and_required(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    assert analyst(fake).run(ctx(sworld, " aaa ")).output.ticker == STOCK
    with pytest.raises(
        ConfigError, match=r"sentiment_analyst needs inputs\['symbol'\] \(a ticker\)"
    ):
        analyst(fake).run(AgentContext(sworld.view()))


# --- a good, anchored report ------------------------------------------------------------------


def test_a_cited_anchored_report_is_ok_with_the_exact_baseline(sworld: SentimentWorld) -> None:
    good = report(baseline_score=0.9)  # the model's baseline is replaced
    fake = FakeLLM({STEP: good})
    out = analyst(fake).run(ctx(sworld))
    assert not out.low_quality and out.problems == () and out.trace.status == "ok"
    assert out.output == anchored(good, base(sworld))
    assert out.output.baseline_score == sworld.view().sentiment(STOCK).score  # not -0.70
    assert out.output.sentiment_score == -0.6
    assert isinstance(out.output, SentimentReport)
    assert SentimentReport.model_validate_json(out.trace.output_json or "") == out.output
    assert out.trace.llm_calls == 1


def test_a_justified_divergence_keeps_its_score(sworld: SentimentWorld) -> None:
    good = report(score=0.2, div=divergence(NEUTRAL_ARTICLE))
    out = analyst(FakeLLM({STEP: good})).run(ctx(sworld))
    assert out.trace.status == "ok" and out.problems == ()
    assert out.output.sentiment_score == 0.2 and out.output.divergence == good.divergence
    assert NEUTRAL_ARTICLE in [e.id for e in out.evidence]  # a citation, returned with it


def test_a_score_on_the_edge_of_the_band_is_anchored(sworld: SentimentWorld) -> None:
    edge = base(sworld) + BAND
    out = analyst(FakeLLM({STEP: report(score=edge)})).run(ctx(sworld))
    assert out.trace.status == "ok" and out.output.sentiment_score == edge


# --- the validator ----------------------------------------------------------------------------


JUST = frozenset({TOP, NEUTRAL_ARTICLE, "social:st-1"})


@pytest.mark.parametrize(
    ("score", "div", "baseline", "expected"),
    [
        (-0.6, None, -0.7, []),
        (-0.4, None, -0.7, []),  # on the edge
        (-1.0, None, -0.7, []),
        (-0.7 + 0.3 + 1e-10, None, -0.7, []),  # float slack
        (0.2, ScoreDivergence(explanation="x", evidence_ids=(NEUTRAL_ARTICLE,)), -0.7, []),
        (0.2, ScoreDivergence(explanation="x", evidence_ids=("social:st-1", LEXS)), -0.7, []),
        (None, None, None, []),
        (0.4, ScoreDivergence(explanation="x", evidence_ids=("social:st-1",)), None, []),
    ],
)
def test_anchoring_problems_accepts(
    score: float | None, div: ScoreDivergence | None, baseline: float | None, expected: list[str]
) -> None:
    assert anchoring_problems(report(score=score, div=div), baseline, BAND, JUST) == expected


def test_anchoring_problems_outside_the_band_without_a_divergence() -> None:
    (problem,) = anchoring_problems(report(score=0.2), -0.7, BAND, JUST)
    assert problem == (
        "sentiment_score +0.20 is 0.90 from the numeric baseline -0.70, more than the band of "
        "0.3: move it into [-1.00, -0.40], or keep it and add a divergence whose evidence_ids "
        "cite the stock's own articles (news:) or social posts (social:) that show what the "
        "lexicon misreads"
    )
    (low,) = anchoring_problems(report(score=-1.0), -0.6, BAND, JUST)
    assert low.startswith("sentiment_score -1.00 is 0.40 from the numeric baseline -0.60")
    assert "move it into [-0.90, -0.30]" in low


def test_a_divergence_must_cite_the_stocks_own_articles_or_posts() -> None:
    bad = ScoreDivergence(explanation="x", evidence_ids=(LEXS, "news:alpaca-b079"))
    problems = anchoring_problems(report(score=0.2, div=bad), -0.7, BAND, JUST)
    assert problems == [
        f"divergence: its evidence_ids ({LEXS}, news:alpaca-b079) include none of the stock's "
        "own articles (news:) or social posts (social:) shown for it: a computed item (sent:, "
        "lexs:, soc:, si:, gap:) or another stock's item cannot justify a score away from the "
        "baseline",
        "sentiment_score +0.20 is 0.90 from the numeric baseline -0.70, more than the band of "
        "0.3: move it into [-1.00, -0.40], or keep it and add a divergence whose evidence_ids "
        "cite the stock's own articles (news:) or social posts (social:) that show what the "
        "lexicon misreads",
    ]
    # inside the band an invalid divergence is still a problem (it claims what it cannot show)
    inside = anchoring_problems(report(score=-0.6, div=bad), -0.7, BAND, JUST)
    assert len(inside) == 1 and inside[0].startswith("divergence: its evidence_ids")


def test_a_baseline_needs_a_score() -> None:
    assert anchoring_problems(report(score=None), -0.7, BAND, JUST) == [
        "sentiment_score is required: the numeric baseline is -0.70, so give your score in "
        "[-1.00, -0.40] (or further away with a divergence citing the stock's own articles or "
        "posts)"
    ]


def test_without_a_baseline_the_score_is_null_unless_justified() -> None:
    assert anchoring_problems(report(score=0.4), None, BAND, JUST) == [
        "there is no numeric baseline today (no article in its window), so sentiment_score "
        "must be null, not +0.40, unless a divergence cites the stock's own articles (news:) or "
        "social posts (social:)"
    ]


def test_the_band_comes_from_the_argument() -> None:
    assert anchoring_problems(report(score=0.2), -0.7, 1.0, JUST) == []
    assert SCORE_SLACK == 1e-9


# --- repairs, low quality and the enforcement ---------------------------------------------------


def test_an_out_of_band_report_gets_a_repair_turn_and_passes_when_repaired(
    sworld: SentimentWorld,
) -> None:
    fake = FakeLLM({STEP: report(score=0.2), REPAIR: report()})
    out = analyst(fake).run(ctx(sworld))
    assert out.trace.status == "ok" and out.output == anchored(report(), base(sworld))
    repair = fake.calls[1].messages[-1].content
    assert "sentiment_score +0.20 is 0.90 from the numeric baseline -0.70" in repair


def test_an_unrepaired_out_of_band_score_is_low_quality_and_clamped(sworld: SentimentWorld) -> None:
    stubborn = report(score=0.2, confidence=0.9)
    out = analyst(FakeLLM({STEP: stubborn, REPAIR: stubborn})).run(ctx(sworld))
    assert out.low_quality and out.trace.status == "low_quality"
    b = base(sworld)
    assert out.output.sentiment_score == b + BAND  # the nearest edge of the band
    assert out.output.baseline_score == b
    assert out.output.confidence == CONFIG.agents.low_quality_confidence_cap
    assert json.loads(out.trace.output_json or "{}")["sentiment_score"] == b + BAND
    assert len(out.problems) == 1 and out.problems[0].startswith("sentiment_score +0.20")


def test_an_unrepaired_score_below_the_band_is_clamped_to_its_lower_edge(
    sworld: SentimentWorld,
) -> None:
    day = CAL.next_session(news_days()[60])  # baseline +0.66
    b = sworld.view(day=day).sentiment(STOCK).score
    level = f"sent:{STOCK}:{day.isoformat()}:level"
    stubborn = report(
        score=-0.5,
        as_of=day,
        summary="\n".join(f"{s}: The mood is positive [E:{level}]." for s in SECTIONS),
        sigs=signals(Direction.LONG, Direction.LONG, Direction.FLAT, ids=(level,)),
        risks=(),
    )
    out = analyst(FakeLLM({STEP: stubborn, REPAIR: stubborn})).run(ctx(sworld, day=day))
    assert out.low_quality and out.output.sentiment_score == b - BAND


def test_a_divergence_citing_a_computed_item_is_dropped_and_the_score_clamped(
    sworld: SentimentWorld,
) -> None:
    stubborn = report(score=0.2, div=divergence(LEXS))
    fake = FakeLLM({STEP: stubborn, REPAIR: stubborn})
    out = analyst(fake).run(ctx(sworld))
    assert out.low_quality
    assert out.output.divergence is None and out.output.sentiment_score == base(sworld) + BAND
    assert "include none of the stock's own articles" in fake.calls[1].messages[-1].content


def test_a_divergence_citing_another_stocks_article_does_not_count(sworld: SentimentWorld) -> None:
    day = CAL.next_session(news_days()[60])  # both AAA and BBB have recent articles
    view = sworld.view(day=day)
    peer = st.sentiment_series(view, QUIET)[5].id  # BBB's article with the most weight
    assert peer.startswith("news:alpaca-b")
    level = f"sent:{STOCK}:{day.isoformat()}:level"
    stubborn = report(
        score=-0.5,
        as_of=day,
        summary="\n".join(f"{s}: The mood is positive [E:{level}]." for s in SECTIONS),
        sigs=signals(Direction.LONG, Direction.LONG, Direction.FLAT, ids=(level,)),
        risks=(),
        div=divergence(peer),
    )
    call = ToolCall(id="t1", name="get_sentiment_series", arguments={"symbol": QUIET})
    fake = FakeLLM(
        {STEP: FakeReply(tool_calls=(call,)), (AGENT, "round-2"): stubborn, REPAIR: stubborn}
    )
    out = analyst(fake).run(ctx(sworld, day=day))
    assert peer in out.trace.evidence_ids and out.citations.ok  # shown, so a valid citation ...
    assert out.low_quality  # ... but not a justification
    assert "include none of the stock's own articles" in fake.calls[2].messages[-1].content
    b = view.sentiment(STOCK).score
    assert out.output.sentiment_score == b - BAND and out.output.divergence is None


def test_a_missing_score_is_asked_for_then_set_to_the_baseline(sworld: SentimentWorld) -> None:
    stubborn = report(score=None)
    fake = FakeLLM({STEP: stubborn, REPAIR: stubborn})
    out = analyst(fake).run(ctx(sworld))
    assert out.low_quality and out.output.sentiment_score == base(sworld)
    assert "sentiment_score is required" in fake.calls[1].messages[-1].content


def test_an_invalid_divergence_inside_the_band_is_dropped(sworld: SentimentWorld) -> None:
    stubborn = report(score=-0.6, div=divergence(LEXS))
    out = analyst(FakeLLM({STEP: stubborn, REPAIR: stubborn})).run(ctx(sworld))
    assert out.low_quality and out.output.divergence is None
    assert out.output.sentiment_score == -0.6  # inside the band: kept


def test_every_report_that_leaves_the_agent_is_anchored(sworld: SentimentWorld) -> None:
    """The acceptance criterion, whatever the model answers: within the band, or a divergence
    citing the stock's own article or post."""
    view = sworld.view()
    allowed = st.justifiers(st.prefetch(view, STOCK))
    b = base(sworld)
    answers = [
        report(score=s, div=d)
        for s in (-1.0, -0.9, -0.6, -0.39, 0.0, 0.5, 1.0, None)
        for d in (None, divergence(LEXS), divergence(NEUTRAL_ARTICLE))
    ]
    for answer in answers:
        out = analyst(FakeLLM({STEP: answer, REPAIR: answer})).run(ctx(sworld))
        score = out.output.sentiment_score
        assert out.output.baseline_score == b and score is not None
        justified = out.output.divergence is not None and bool(
            set(out.output.divergence.evidence_ids) & allowed
        )
        assert justified or abs(score - b) <= BAND + SCORE_SLACK, answer
        assert anchoring_problems(out.output, b, BAND, allowed) == []


# --- report checks ----------------------------------------------------------------------------


def _without(name: str) -> tuple[Signal, ...]:
    return tuple(s for s in signals() if s.name != name)


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (report(ticker="BBB"), "ticker must be AAA, not BBB"),
        (report(as_of=date(2024, 5, 31)), "as_of must be 2024-06-03, not 2024-05-31"),
        (report(analyst="someone"), 'analyst must be "sentiment_analyst", not "someone"'),
        (
            report(sigs=_without("contrarian")),
            "signals must be exactly sentiment_level, sentiment_trend, contrarian (each once); "
            "got sentiment_level, sentiment_trend",
        ),
        (
            report(summary=f"Level vs trend: down [E:{LEVEL}]."),
            "the summary needs these sections, in order, each starting a line with its label "
            'and a colon: "Divergence from price:", "Extremes and contrarian risk:", '
            '"Source quality:", "Score vs baseline:"',
        ),
        (report(risks=("The mood may turn in 5 days.",)), "risks[0]: The mood may turn in 5 days."),
        (
            report(
                score=0.2,
                div=divergence(
                    NEUTRAL_ARTICLE,
                    explanation="The word list misreads 3 articles. They report results.",
                ),
            ),
            '"divergence: The word list misreads 3 articles."',
        ),
        (
            report(sigs=signals(contrarian=Direction.SHORT)),
            "contrarian: the baseline is an extreme low (percentile 8), so a contrarian signal "
            "is LONG (pessimism may be overdone) or FLAT, not SHORT",
        ),
    ],
)
def test_a_report_problem_gets_a_repair_turn(
    sworld: SentimentWorld, bad: SentimentReport, problem: str
) -> None:
    fake = FakeLLM({STEP: bad, REPAIR: report()})
    out = analyst(fake).run(ctx(sworld))
    assert out.trace.status == "ok" and out.output == anchored(report(), base(sworld))
    assert problem in fake.calls[1].messages[-1].content


def test_a_number_the_cited_evidence_does_not_hold(sworld: SentimentWorld) -> None:
    bad_summary = report(
        summary="\n".join(f"{s}: The score is -0.55 [E:{LEVEL}]." for s in SECTIONS)
    )
    fake = FakeLLM({STEP: bad_summary, REPAIR: report()})
    assert analyst(fake).run(ctx(sworld)).trace.status == "ok"
    assert "The score is -0.55" in fake.calls[1].messages[-1].content
    wrong = divergence(NEUTRAL_ARTICLE, explanation=f"The lexicon scores it -0.40 [E:{TOP}].")
    fake = FakeLLM({STEP: report(score=0.2, div=wrong), REPAIR: report()})
    assert analyst(fake).run(ctx(sworld)).trace.status == "ok"
    repair = fake.calls[1].messages[-1].content
    assert "every number must be stated by an evidence item cited in the same sentence" in repair
    assert "divergence[0]: The lexicon scores it -0.40" in repair
    right = divergence(
        NEUTRAL_ARTICLE, explanation=f"The lexicon scores the newest -1.00 [E:{LEXS}]."
    )
    out = analyst(FakeLLM({STEP: report(score=0.2, div=right)})).run(ctx(sworld))
    assert out.trace.status == "ok" and out.problems == ()


def test_an_unknown_divergence_id_gets_the_citation_repair(sworld: SentimentWorld) -> None:
    bad = report(score=0.2, div=divergence("news:alpaca-zzz"))
    fake = FakeLLM({STEP: bad, (AGENT, "evidence_repair"): report()})
    out = analyst(fake).run(ctx(sworld))
    assert out.trace.status == "ok"
    assert "news:alpaca-zzz" in fake.calls[1].messages[-1].content


def test_a_schema_violation_is_repaired_by_the_gateway(sworld: SentimentWorld) -> None:
    """A score outside [-1, 1] fails the schema; the gateway asks again."""
    good = report()
    data = good.model_dump(mode="json")
    data["sentiment_score"] = 1.5
    fake = FakeLLM({STEP: [FakeReply(content=json.dumps(data)), good]})
    out = analyst(fake).run(ctx(sworld))
    assert out.output == anchored(good, base(sworld)) and out.trace.status == "ok"
    assert "sentiment_score" in fake.calls[1].messages[-1].content


# --- the contrarian rule ----------------------------------------------------------------------


def test_contrarian_problems_unit() -> None:
    def sig(d: Direction) -> SentimentReport:
        return report(sigs=signals(contrarian=d))

    low = st.SentimentReading(-0.7, 9, 1.8, 90, 90, 0.08, -0.1, 0.5, "low", "8")
    high = low.__class__(0.9, 9, 1.8, 90, 90, 0.95, 0.1, 0.5, "high", "95")
    plain = low.__class__(0.1, 9, 1.8, 90, 90, 0.5, 0.1, 0.5, None, "50")
    thin = low.__class__(0.1, 9, 1.8, 90, 10, None, None, None, None, None)
    near = low.__class__(0.1, 9, 1.8, 90, 81, 145 / 162, 0.1, 0.5, None, "89.5")
    assert contrarian_problems(sig(Direction.LONG), low) == []
    assert contrarian_problems(sig(Direction.FLAT), low) == []
    assert contrarian_problems(sig(Direction.SHORT), high) == []
    assert contrarian_problems(sig(Direction.FLAT), high) == []
    assert contrarian_problems(sig(Direction.LONG), high) == [
        "contrarian: the baseline is an extreme high (percentile 95), so a contrarian signal is "
        "SHORT (optimism may be overdone) or FLAT, not LONG"
    ]
    assert contrarian_problems(sig(Direction.FLAT), plain) == []
    assert contrarian_problems(sig(Direction.SHORT), plain) == [
        "contrarian: the baseline is not extreme against the stock's own history (percentile "
        "50), so the contrarian signal must be FLAT, not SHORT"
    ]
    assert contrarian_problems(sig(Direction.LONG), thin) == [
        "contrarian: there is no percentile (no baseline or too short a history), so the "
        "contrarian signal must be FLAT, not LONG"
    ]
    assert contrarian_problems(sig(Direction.FLAT), thin) == []
    # re-audit R1: the message writes the percentile as the level item does (89.506 is not
    # "90", which would read as an extreme)
    assert contrarian_problems(sig(Direction.SHORT), near) == [
        "contrarian: the baseline is not extreme against the stock's own history (percentile "
        "89.5), so the contrarian signal must be FLAT, not SHORT"
    ]


def test_a_contrarian_call_on_a_reading_that_is_not_extreme_is_repaired(
    sworld: SentimentWorld,
) -> None:
    day = CAL.next_session(news_days()[60])  # percentile 39: not extreme
    level = f"sent:{STOCK}:{day.isoformat()}:level"
    good = report(
        score=0.6,
        as_of=day,
        summary="\n".join(f"{s}: The mood is positive [E:{level}]." for s in SECTIONS),
        sigs=signals(Direction.LONG, Direction.LONG, Direction.FLAT, ids=(level,)),
        risks=(),
    )
    bad = good.model_copy(
        update={"signals": signals(Direction.LONG, Direction.LONG, Direction.SHORT, ids=(level,))}
    )
    fake = FakeLLM({STEP: bad, REPAIR: good})
    out = analyst(fake).run(ctx(sworld, day=day))
    assert out.trace.status == "ok"
    assert "percentile 39), so the contrarian signal must be FLAT, not SHORT" in (
        fake.calls[1].messages[-1].content
    )


# --- no baseline --------------------------------------------------------------------------------


def test_without_a_baseline_a_good_report_passes(sworld: SentimentWorld) -> None:
    out = analyst(FakeLLM({STEP: no_baseline_report()})).run(ctx(sworld, QUIET))
    assert out.trace.status == "ok" and out.problems == ()
    assert out.output.sentiment_score is None and out.output.baseline_score is None
    assert out.output.confidence == 0.2


def test_without_a_baseline_the_report_must_say_so_stay_flat_cap_and_drop_its_score(
    sworld: SentimentWorld,
) -> None:
    bad = no_baseline_report(
        summary="\n".join(f"{s}: The mood is bright [E:{QLEVEL}]." for s in SECTIONS),
        sigs=signals(Direction.LONG, Direction.FLAT, Direction.FLAT, ids=(QLEVEL,)),
        score=0.4,
        confidence=0.8,
    )
    fake = FakeLLM({STEP: bad, REPAIR: no_baseline_report()})
    out = analyst(fake).run(ctx(sworld, QUIET))
    assert out.trace.status == "ok" and out.output == no_baseline_report()
    repair = fake.calls[1].messages[-1].content
    assert (
        "there is no numeric baseline today (no article in its window): say so plainly in "
        '"Level vs trend:" (for example "There are no news articles about this stock in the '
        'last 14 days, so there is no baseline")'
    ) in repair
    assert "without a baseline the confidence must be at most 0.2, not 0.8" in repair
    assert "without a baseline the sentiment_level signal must be FLAT, not LONG" in repair
    assert "so sentiment_score must be null, not +0.40" in repair


def test_without_a_baseline_the_enforcement_holds_when_the_repair_fails(
    sworld: SentimentWorld,
) -> None:
    stubborn = no_baseline_report(score=0.4, confidence=0.9)
    out = analyst(FakeLLM({STEP: stubborn, REPAIR: stubborn})).run(ctx(sworld, QUIET))
    assert out.low_quality and out.trace.status == "low_quality"
    assert out.output.sentiment_score is None and out.output.baseline_score is None
    assert out.output.confidence == 0.2  # below the low-quality cap of 0.3
    assert json.loads(out.trace.output_json or "{}")["confidence"] == 0.2


def test_the_no_baseline_cap_comes_from_the_config(sworld: SentimentWorld) -> None:
    config = AtlasConfig.model_validate(
        {"agents": {"sentiment": {"no_baseline_confidence_cap": 0.1}}}
    )
    fake = FakeLLM({STEP: no_baseline_report(confidence=0.1)})
    out = analyst(fake, config).run(ctx(sworld, QUIET, config=config))
    assert out.trace.status == "ok"
    assert "at most 0.1" in fake.calls[0].messages[0].content


def test_a_stock_with_no_news_at_all_has_no_baseline(sworld: SentimentWorld) -> None:
    level = f"sent:{SILENT}:{DAY}:level"
    good = no_baseline_report(
        symbol=SILENT,
        summary=no_baseline_report().summary.replace(QUIET, SILENT),
        sigs=signals(Direction.FLAT, Direction.FLAT, Direction.FLAT, ids=(level,)),
    )
    out = analyst(FakeLLM({STEP: good})).run(ctx(sworld, SILENT))
    assert out.trace.status == "ok" and out.output.baseline_score is None


def _no_news_lake(root: Path) -> Lake:
    full = Lake(root / "full", registry=DEFAULT_REGISTRY.copy())
    write_world(full, future=False)
    lake = Lake(root / "part", registry=DEFAULT_REGISTRY.copy())
    for name in ("prices_daily", "instruments", "index_membership", "social_posts"):
        lake.write_table(name, full.read_table(name), mode="upsert")
    return lake


def test_a_missing_news_table_is_the_no_baseline_path_with_a_citable_gap(
    sworld: SentimentWorld, tmp_path: Path
) -> None:
    """No news table: the series is a gap; a stock's own social post may still justify a score
    (with a divergence); the confidence cap holds."""
    view = DataView(_no_news_lake(tmp_path), AS_OF, SOCIAL_CONFIG, lexicon=sworld.lexicon)
    gap = f"gap:{STOCK}:{DAY}:get_sentiment_series"
    lines = {
        "Level vs trend": f"There are no news articles to score, so no baseline [E:{gap}].",
    }
    summary = "\n".join(
        f"{s}: {lines.get(s, f'Only posts are known [E:{gap}].')}" for s in SECTIONS
    )
    good = report(
        summary=summary,
        sigs=signals(Direction.FLAT, Direction.FLAT, Direction.FLAT, ids=(gap,)),
        risks=(),
        score=0.4,
        div=divergence("social:st-1", explanation="The newest post is bullish."),
        confidence=0.2,
    )
    fake = FakeLLM({STEP: good})
    out = analyst(fake, SOCIAL_CONFIG).run(AgentContext(view, inputs={"symbol": STOCK}))
    assert f"[E:{gap}] " in user_text(fake.calls[0])
    assert out.trace.status == "ok" and out.problems == ()
    assert out.output.sentiment_score == 0.4 and out.output.baseline_score is None
    assert out.output.divergence == good.divergence


# --- failure modes, tools and memory ----------------------------------------------------------


def test_a_blocked_symbol_fails_the_run_with_a_failed_trace(
    sworld: SentimentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(DataView, "blocked", property(lambda self: frozenset({STOCK})))
    fake = FakeLLM({STEP: report()})
    agent = analyst(fake)
    with pytest.raises(DataError, match="blocked"):
        agent.run(ctx(sworld))
    assert fake.calls == []  # nothing spent
    (trace,) = agent.traces.traces()
    assert trace.status == "failed" and "blocked" in (trace.error or "")


def test_the_contrarian_reading_never_hides_a_blocked_symbol(
    sworld: SentimentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-audit (coverage): `_reading` turns a gap into "no reading" but lets a blocked
    symbol's `DataError` through (a run never reaches it: the prefetch fails first)."""
    context = ctx(sworld)
    monkeypatch.setattr(DataView, "blocked", property(lambda self: frozenset({STOCK})))
    with pytest.raises(DataError, match="blocked"):
        analyst(FakeLLM({}))._reading(context)


def test_the_model_may_compare_with_another_stock(sworld: SentimentWorld) -> None:
    call = ToolCall(id="t1", name="get_sentiment_series", arguments={"symbol": QUIET})
    fake = FakeLLM({STEP: FakeReply(tool_calls=(call,)), (AGENT, "round-2"): report()})
    out = analyst(fake).run(ctx(sworld))
    assert [(c.name, c.error) for c in out.trace.tool_calls] == [("get_sentiment_series", None)]
    assert out.trace.status == "ok" and QLEVEL in out.trace.evidence_ids


def test_social_posts_reach_the_prompt_when_enabled(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    out = analyst(fake, SOCIAL_CONFIG).run(ctx(sworld, config=SOCIAL_CONFIG))
    user = user_text(fake.calls[0])
    for post in ("social:st-1", "social:st-2", "social:rd-1"):
        assert f"[E:{post}]" in user and post in out.trace.evidence_ids
    assert "social:st-0" not in user  # older than the 7-day window


def test_memories_reach_the_prompt_point_in_time(sworld: SentimentWorld) -> None:
    from atlas.agents.memory import AgentMemory, HashEmbedder

    cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    known = "AAA sentiment: extreme pessimism has reversed within weeks before."
    later = "AAA sentiment: a lesson written after the as-of must not show."
    memory.add_lesson(AGENT, known, created_at=datetime(2024, 5, 1, tzinfo=UTC))
    memory.add_lesson(AGENT, later, created_at=datetime(2024, 6, 5, tzinfo=UTC))
    fake = FakeLLM({STEP: report()})
    context = AgentContext(sworld.view(), memory=memory, inputs={"symbol": STOCK})
    analyst(fake).run(context)
    user = user_text(fake.calls[0])
    assert known in user and later not in user


def test_the_memory_is_asked_for_this_agent_this_symbol_and_this_query(
    sworld: SentimentWorld,
) -> None:
    seen: list[tuple[object, ...]] = []

    class Spy(AgentContext):
        def recall(self, agent: str, query: str, **kw: object) -> object:  # type: ignore[override]
            seen.append((agent, query, kw.get("symbol")))
            return super().recall(agent, query, **kw)  # type: ignore[arg-type]

    analyst(FakeLLM({STEP: report()})).run(Spy(sworld.view(), inputs={"symbol": STOCK}))
    assert seen == [(AGENT, MEMORY_QUERY.format(symbol=STOCK), STOCK)]
    assert MEMORY_QUERY.startswith("{symbol} sentiment")


def test_without_a_memory_the_prompt_says_so(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    analyst(fake).run(ctx(sworld))
    assert "(no memories)" in user_text(fake.calls[0])


def test_a_custom_tool_registry_is_kept() -> None:
    custom = sentiment_registry()
    assert analyst(FakeLLM({}), tool_registry=custom)._registry is custom
    assert analyst(FakeLLM({}))._registry is not custom


def test_uncited_numbers_is_the_shared_check() -> None:
    assert uncited_numbers("The score is -0.70.") == ["The score is -0.70."]


def test_the_band_in_the_messages_is_rounded_inwards() -> None:
    """The baseline -0.6954 shows as -0.70; its band is [-0.9954, -0.3954]. Rounded to the
    nearest it would read [-1.00, -0.40], and -1.00 is outside: the message must name a range
    whose two-decimal ends are inside the band."""
    (problem,) = anchoring_problems(report(score=0.2), -0.6954, BAND, JUST)
    assert "move it into [-0.99, -0.40]" in problem
    (missing,) = anchoring_problems(report(score=None), -0.6954, BAND, JUST)
    assert "give your score in [-0.99, -0.40]" in missing
    for score in (-0.99, -0.40):
        assert anchoring_problems(report(score=score), -0.6954, BAND, JUST) == []
    assert anchoring_problems(report(score=-1.0), -0.6954, BAND, JUST) != []
    (exact,) = anchoring_problems(report(score=0.5), -0.7, BAND, JUST)
    assert "[-1.00, -0.40]" in exact  # ends that are exact stay as they are


def test_the_band_in_the_messages_stays_on_the_scale() -> None:
    """Re-audit R2: a baseline near +1 or -1 has a band that runs past the scale; the message
    names only the part of it a score can take (a score beyond [-1, 1] fails the schema)."""
    (missing,) = anchoring_problems(report(score=None), 0.9, BAND, JUST)
    assert "give your score in [+0.60, +1.00]" in missing
    (low,) = anchoring_problems(report(score=0.0), -0.85, BAND, JUST)
    assert "move it into [-1.00, -0.55]" in low
    (wide,) = anchoring_problems(report(score=None), 0.0, 2.0, JUST)
    assert "give your score in [-1.00, +1.00]" in wide


@pytest.mark.parametrize("baseline", [-1.0, -0.6954, -0.0049, 0.0, 0.1015, 0.333, 0.9951, 1.0])
def test_the_narrowest_band_still_names_a_score(baseline: float) -> None:
    """Re-audit R2: with the smallest band the settings allow (0.01) the inward-rounded band
    is never empty, and both its ends are anchored scores."""
    (missing,) = anchoring_problems(report(score=None), baseline, 0.01, JUST)
    ends = missing.split("give your score in [")[1].split("]")[0].split(", ")
    low, high = (float(e) for e in ends)
    assert low <= high
    for end in (low, high):
        assert anchoring_problems(report(score=end), baseline, 0.01, JUST) == []


def test_non_round_extreme_bounds_reach_the_prompt(sworld: SentimentWorld) -> None:
    """Re-audit R1: the prompt writes the bounds exactly (0.925 is 92.5, not 92)."""
    config = AtlasConfig.model_validate({"agents": {"sentiment": {"extreme_percentile": 0.925}}})
    fake = FakeLLM({STEP: report(), REPAIR: report()})  # AAA is not extreme at 0.925
    analyst(fake, config).run(ctx(sworld, config=config))
    system = fake.calls[0].messages[0].content
    assert "at or above percentile 92.5" in system and "at or below percentile 7.5" in system


def test_the_prompt_warns_that_the_baseline_is_shown_rounded(sworld: SentimentWorld) -> None:
    fake = FakeLLM({STEP: report()})
    analyst(fake).run(ctx(sworld))
    assert "shows it rounded to two decimals" in fake.calls[0].messages[0].content


# --- the recorded live run --------------------------------------------------------------------


def test_the_recorded_aapl_run_replays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brief acceptance, offline: the recorded report replays from the cache with no main lake,
    no key and no provider call; it validates, cites only shown evidence, tags every number
    and is anchored on the exact baseline."""
    from recorded import recorded_run, replay_config, replay_lake
    from recorded_sentiment import AS_OF as DAY
    from recorded_sentiment import FIXTURE, SYMBOL, replay_lexicon

    from atlas.llm import build_gateway
    from atlas.llm.providers.offline import OfflineProvider

    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    lake = replay_lake(tmp_path, FIXTURE)
    config = replay_config(lake.root)
    gateway = build_gateway(config, lake=lake)
    assert isinstance(gateway.provider, OfflineProvider)
    agent = SentimentAnalyst(gateway, config=config, traces=TraceStore())
    view = DataView(lake, DAY, config, lexicon=replay_lexicon(tmp_path))
    out = agent.run(AgentContext(view, inputs={"symbol": SYMBOL}))
    run = recorded_run(FIXTURE)
    expected = SentimentReport.model_validate_json((FIXTURE / "expected_report.json").read_text())
    assert out.output == expected
    assert agent.prompt_version == run["prompt_version"]
    assert out.trace.llm_calls == out.trace.cache_hits == run["llm_calls"]
    assert out.trace.cost_usd == 0.0
    assert out.trace.status == run["status"] == "ok"
    assert out.citations.ok and out.problems == ()
    assert set(out.citations.cited) <= set(out.trace.evidence_ids)
    assert uncited_numbers(out.output.summary) == []
    assert all(uncited_numbers(risk) == [] for risk in out.output.risks)
    assert sorted(s.name for s in out.output.signals) == sorted(SIGNALS)
    assert (out.output.ticker, out.output.as_of) == (SYMBOL, DAY)
    # anchored: the exact baseline, and the score within the band of it
    baseline = view.sentiment(SYMBOL).score
    assert out.output.baseline_score == baseline
    assert out.output.sentiment_score is not None
    assert abs(out.output.sentiment_score - baseline) <= BAND
    allowed = st.justifiers(st.prefetch(view, SYMBOL))
    assert anchoring_problems(out.output, baseline, BAND, allowed) == []


# --- edges found by mutation testing (part 5) --------------------------------------------------


def _band_ends(baseline: float, band: float) -> tuple[float, float]:
    (missing,) = anchoring_problems(report(score=None), baseline, band, JUST)
    low, high = missing.split("give your score in [")[1].split("]")[0].split(", ")
    return float(low), float(high)


@pytest.mark.parametrize("band", [0.3, 0.05, 0.01])
def test_the_band_in_the_messages_is_exactly_the_validators(band: float) -> None:
    """Part 5 (a mutant of `_band`): each end the message names is a score the validator
    accepts, and one cent further is not. Baselines a few billionths inside a cent boundary
    (0.130000004 - 0.3 = -0.169999996) once gave an end the validator refused (-0.17)."""
    import random

    rng = random.Random(32)
    tricky = [0.130000004, -0.130000004, 0.13000000004, -0.6954, 0.0, 1.0, -1.0]
    for b in tricky + [rng.uniform(-1.0, 1.0) for _ in range(300)]:
        low, high = _band_ends(b, band)
        assert low <= high, b
        for end in (low, high):
            assert anchoring_problems(report(score=end), b, band, JUST) == [], (b, end)
        if low - 0.01 >= -1.0:
            assert anchoring_problems(report(score=round(low - 0.01, 2)), b, band, JUST), b
        if high + 0.01 <= 1.0:
            assert anchoring_problems(report(score=round(high + 0.01, 2)), b, band, JUST), b


def test_a_band_end_exactly_on_the_slack_is_named() -> None:
    """Part 6 (mutant `_band` 5): a cent exactly `band + SCORE_SLACK` from the baseline (an
    exact float tie) passes the validator, so the message names that cent as the end, not the
    one inside it."""
    import math

    band = 0.3
    limit = band + SCORE_SLACK
    ties = []
    for cents in (-50, 13, 70):
        for side in (1, -1):  # 1: the cent is the upper end; -1: the lower end
            b = math.nextafter(cents / 100 - side * limit, -math.inf)
            for _ in range(8):
                if -1.0 <= b <= 1.0 and abs(cents / 100 - b) == limit:
                    ties.append((cents, side, b))
                    break
                b = math.nextafter(b, math.inf)
    assert {(c, s) for c, s, _ in ties} >= {(-50, 1), (13, 1), (70, 1), (13, -1)}
    for cents, side, b in ties:
        assert anchoring_problems(report(score=cents / 100), b, band, JUST) == [], b
        low, high = _band_ends(b, band)
        assert (high if side == 1 else low) == cents / 100, (cents, b)


def test_the_band_slack_is_inclusive() -> None:
    assert anchoring_problems(report(score=BAND + SCORE_SLACK), 0.0, BAND, JUST) == []
    assert anchoring_problems(report(score=BAND + 2 * SCORE_SLACK), 0.0, BAND, JUST) != []


def test_finalize_keeps_a_score_within_the_slack_and_clamps_beyond(
    sworld: SentimentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    import atlas.agents.research.sentiment as module

    monkeypatch.setattr(module, "baseline", lambda view, symbol: 0.0)
    agent, context = analyst(FakeLLM({})), ctx(sworld)
    for kept in (BAND + SCORE_SLACK / 2, BAND + SCORE_SLACK, -BAND - SCORE_SLACK):
        assert agent.finalize(context, report(score=kept)).sentiment_score == kept
    assert agent.finalize(context, report(score=BAND + 2 * SCORE_SLACK)).sentiment_score == BAND
    assert agent.finalize(context, report(score=-0.9)).sentiment_score == -BAND


def test_the_missing_symbol_message_is_exact(sworld: SentimentWorld) -> None:
    with pytest.raises(ConfigError) as err:
        analyst(FakeLLM({STEP: report()})).run(AgentContext(sworld.view()))
    assert str(err.value) == "sentiment_analyst needs inputs['symbol'] (a ticker)"


def test_no_signals_at_all_are_named(sworld: SentimentWorld) -> None:
    bare = report().model_copy(update={"signals": ()})
    fake = FakeLLM({STEP: bare, REPAIR: report()})
    analyst(fake).run(ctx(sworld))
    assert (
        "signals must be exactly sentiment_level, sentiment_trend, contrarian (each once); "
        "got none" in fake.calls[1].messages[-1].content
    )


def test_uncited_numbers_are_listed_from_the_summary_risks_and_divergence(
    sworld: SentimentWorld,
) -> None:
    summary = "\n".join(
        f"{s}: {'The mood fell 4 points.' if i == 0 else f'Negative [E:{LEVEL}].'}"
        for i, s in enumerate(SECTIONS)
    )
    bad = report(
        summary=summary,
        risks=("A cited risk [E:news:alpaca-a099].", "It may turn in 5 days."),
        score=0.2,
        div=divergence(
            NEUTRAL_ARTICLE,
            explanation=f"The word list misreads 3 articles. They report results [E:{TOP}].",
        ),
    )
    fake = FakeLLM({STEP: bad, REPAIR: report()})
    analyst(fake).run(ctx(sworld))
    repair = fake.calls[1].messages[-1].content
    assert (
        "every sentence that states a number needs an [E:<id>] tag of its evidence; these have "
        "none: " in repair
    )
    for quoted in (
        "The mood fell 4 points.",
        "risks[1]: It may turn in 5 days.",
        "divergence: The word list misreads 3 articles.",
    ):
        assert quoted in repair


@pytest.mark.parametrize("ids", [(LEXS, NEUTRAL_ARTICLE), (NEUTRAL_ARTICLE, LEXS)])
def test_a_divergence_is_cited_by_its_evidence_ids(
    sworld: SentimentWorld, ids: tuple[str, ...]
) -> None:
    """The divergence's evidence ids are the tags of its explanation: a number it states needs
    no inline tag when an id it lists holds it (one id or several)."""
    div = divergence(*ids, explanation="The lexicon scores the newest -1.00.")
    out = analyst(FakeLLM({STEP: report(score=0.2, div=div)})).run(ctx(sworld))
    assert out.trace.status == "ok" and out.problems == ()
    assert out.output.divergence == div and out.output.sentiment_score == 0.2


def test_no_baseline_cannot_leave_a_directional_sentiment_level(sworld: SentimentWorld) -> None:
    good = no_baseline_report()
    signals = tuple(
        s.model_copy(update={"direction": Direction.SHORT, "strength": 0.9})
        if s.name == "sentiment_level"
        else s
        for s in good.signals
    )
    bad = no_baseline_report(sigs=signals)
    result = analyst(FakeLLM({STEP: bad, REPAIR: bad})).run(ctx(sworld, QUIET))
    assert result.low_quality
    level = next(s for s in result.output.signals if s.name == "sentiment_level")
    assert level.direction is Direction.FLAT and level.strength == 0.0
