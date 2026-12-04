"""Stage 35 Task 9: the debate in the research graph (plan D8): the debate slot returns a
`DebateTranscript` (checked like a report), the director gets it, `publish` hands it to the
fund state's `debates`, the stub debate is a scored transcript, and the checkpoint serializer
rebuilds the analysts' report subclasses and the transcript."""

import logging
from datetime import date
from typing import Any

import pytest
from graph_world import DAY

from atlas.agents.debate.scoring import score_entries
from atlas.core.config import DebateConfig
from atlas.core.types import (
    AnalystReport,
    Claim,
    DebateEntry,
    DebatePhase,
    DebateRole,
    DebateTranscript,
    DebateTurn,
    Direction,
    Impact,
    NewsCatalyst,
    NewsReport,
    ScoreDivergence,
    SentimentReport,
    TechnicalReport,
    TechnicalSignal,
    Timing,
    debate_balance,
)
from atlas.core.types import research as research_types
from atlas.orchestration.checkpoint import serializer
from atlas.orchestration.research_graph import ResearchTask, ResearchTeam, build_research_graph
from atlas.orchestration.state import REPORT_TYPES, state_types
from atlas.orchestration.stubs import ANALYSTS, stub_debate, stub_director, stub_team

TASK = ResearchTask("AAA", DAY)


def run(team: ResearchTeam, queue: tuple[str, ...] = ("AAA", "BBB")) -> dict[str, Any]:
    graph = build_research_graph(team, max_concurrency=4)
    return dict(graph.invoke({"as_of": DAY, "research_queue": list(queue)}))


def test_the_stub_debate_is_a_scored_transcript() -> None:
    team = stub_team()
    reports = {name: team.analysts[name](TASK) for name in ANALYSTS}
    t = stub_debate(TASK, reports)
    assert isinstance(t, DebateTranscript) and (t.ticker, t.as_of) == ("AAA", DAY)
    assert [(e.round, e.phase, e.turn.speaker) for e in t.entries] == [
        (1, DebatePhase.OPENING, DebateRole.BULL),
        (1, DebatePhase.OPENING, DebateRole.BEAR),
    ]
    longs = sum(s.direction is Direction.LONG for r in reports.values() for s in r.signals)
    score = score_entries(
        t.entries, DebateConfig().uncited_weight, red_team_target=t.red_team_target
    )
    assert (t.bull_points, t.bear_points) == (score.bull_points, score.bear_points)
    assert (t.bull_points, t.bear_points) == (longs, len(ANALYSTS) - longs)
    assert t.balance == debate_balance(t.bull_points, t.bear_points)
    assert t.evidence == tuple(
        e for r in reports.values() for s in r.signals for e in s.evidence_ids
    )
    assert stub_debate(TASK, reports) == t  # deterministic


def test_the_debates_are_published() -> None:
    out = run(stub_team())
    assert set(out["debates"]) == {"AAA", "BBB"}
    for symbol in ("AAA", "BBB"):
        task = ResearchTask(symbol, DAY)
        assert out["debates"][symbol] == stub_debate(task, out["reports"][symbol])


def test_the_director_gets_the_transcript() -> None:
    seen: dict[str, DebateTranscript] = {}
    stubs = stub_team()

    def director(task: ResearchTask, reports: Any, debate: DebateTranscript) -> Any:
        seen[task.symbol] = debate
        return stub_director(task, reports, debate)

    team = ResearchTeam(analysts=stubs.analysts, debate=stubs.debate, director=director)
    out = run(team, ("AAA",))
    assert seen["AAA"] == out["debates"]["AAA"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ticker": "ZZZ"}, "ticker 'ZZZ'"),
        ({"as_of": date(2024, 3, 4)}, "as_of 2024-03-04"),
    ],
)
def test_a_transcript_of_another_symbol_or_day_drops_the_symbol(
    change: dict[str, Any], message: str
) -> None:
    stubs = stub_team()

    def debate(task: ResearchTask, reports: Any) -> DebateTranscript:
        t = stubs.debate(task, reports)
        return t.model_copy(update=change) if task.symbol == "AAA" else t

    out = run(ResearchTeam(analysts=stubs.analysts, debate=debate, director=stubs.director))
    assert "AAA" not in out["debates"] and "AAA" not in out["theses"]
    assert "AAA" not in out.get("reports", {})
    assert set(out["debates"]) == {"BBB"}
    (error,) = out["errors"]
    assert (error.node, error.symbol, error.kind) == ("debate", "AAA", "DataError")
    assert message in error.message


def test_the_old_list_of_turns_is_refused() -> None:
    stubs = stub_team()

    def debate(task: ResearchTask, reports: Any) -> Any:
        return list(stubs.debate(task, reports).turns)

    out = run(ResearchTeam(analysts=stubs.analysts, debate=debate, director=stubs.director))
    assert out.get("debates", {}) == {} and out.get("theses", {}) == {}
    assert all("expected DebateTranscript" in e.message for e in out["errors"])


def test_every_report_subclass_is_declared() -> None:
    subclasses = {
        cls
        for cls in vars(research_types).values()
        if isinstance(cls, type) and issubclass(cls, AnalystReport)
    }
    assert set(REPORT_TYPES) == subclasses
    names = {name for _, name in state_types()}
    assert {
        "TechnicalReport",
        "TechnicalSignal",
        "Timing",
        "NewsReport",
        "NewsCatalyst",
        "Impact",
        "SentimentReport",
        "ScoreDivergence",
        "DebateTranscript",
        "DebateEntry",
        "DebatePhase",
    } <= names


def _reports() -> dict[str, AnalystReport]:
    technical = TechnicalReport(
        ticker="AAA",
        as_of=DAY,
        analyst="technical",
        summary="Trend up.",
        signals=(
            TechnicalSignal(
                name="trend",
                direction=Direction.LONG,
                strength=0.6,
                evidence_ids=("e1",),
                timing=Timing.WAIT_FOR_PULLBACK,
                suggested_stop_pct=0.08,
            ),
        ),
        risks=("gap risk",),
        confidence=0.7,
    )
    news = NewsReport(
        ticker="AAA",
        as_of=DAY,
        analyst="news",
        summary="Earnings next week.",
        signals=(),
        risks=(),
        confidence=0.5,
        catalysts=(
            NewsCatalyst(
                date=date(2024, 3, 8),
                description="earnings",
                evidence_id="n1",
                expected_impact=Impact.POSITIVE,
            ),
        ),
    )
    sentiment = SentimentReport(
        ticker="AAA",
        as_of=DAY,
        analyst="sentiment",
        summary="Calm.",
        signals=(),
        risks=(),
        confidence=0.4,
        sentiment_score=0.1,
        baseline_score=0.05,
        divergence=ScoreDivergence(explanation="Read better.", evidence_ids=("s1",)),
    )
    return {"technical": technical, "news": news, "sentiment": sentiment}


def _transcript() -> DebateTranscript:
    turn = DebateTurn(
        speaker=DebateRole.BULL,
        claims=(Claim(text="Trend up.", evidence_ids=("rpt:technical:summary",), strength=0.6),),
    )
    return DebateTranscript(
        ticker="AAA",
        as_of=DAY,
        entries=(DebateEntry(round=1, phase=DebatePhase.OPENING, turn=turn, dropped_ids=("x",)),),
        red_team_target=DebateRole.BULL,
        bull_points=1,
        balance=1.0,
        evidence=("rpt:technical:summary",),
    )


def test_report_subclasses_and_the_transcript_survive_a_checkpoint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reports = _reports()
    state = {
        "as_of": DAY,
        "reports": {"AAA": reports},
        "debates": {"AAA": _transcript()},
        "analyst_reports": reports,
        "debate": _transcript(),
    }
    serde = serializer()
    with caplog.at_level(logging.DEBUG):
        back = serde.loads_typed(serde.dumps_typed(state))
    assert back == state
    assert type(back["reports"]["AAA"]["technical"]) is TechnicalReport
    assert type(back["reports"]["AAA"]["technical"].signals[0]) is TechnicalSignal
    assert type(back["analyst_reports"]["news"].catalysts[0]) is NewsCatalyst
    assert type(back["analyst_reports"]["sentiment"].divergence) is ScoreDivergence
    assert type(back["debates"]["AAA"]) is DebateTranscript
    assert type(back["debate"].entries[0]) is DebateEntry
    assert not [r for r in caplog.records if "eserializ" in r.getMessage()]
