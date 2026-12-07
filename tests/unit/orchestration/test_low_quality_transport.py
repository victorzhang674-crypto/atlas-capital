"""Phase 4 checkpoint, Tier 2 item 1 (Codex audit A8, transport half): an analyst's `low_quality`
flag (and the macro outlook's) travels from the slot through the research graph to the debate
and the Director, instead of being dropped with the `AgentOutput`."""

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import pytest
from graph_world import DAY, report
from test_team import FakeAgent, FakeMacro, build_agent_world, config, debaters, task, views

from atlas.agents.debate import DebateProtocol
from atlas.agents.trace import TraceStore
from atlas.core.types import AnalystReport, DebateTranscript, InvestmentThesis
from atlas.llm import LLMGateway
from atlas.orchestration.research_graph import (
    AnalystResult,
    ResearchReports,
    ResearchTask,
    ResearchTeam,
    build_research_subgraph,
)
from atlas.orchestration.stubs import stub_team
from atlas.orchestration.team import analyst_slot, debate_slot, research_team

INPUT: dict[str, Any] = {"symbol": "AAA", "as_of": DAY}


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Any:
    return build_agent_world(tmp_path_factory.mktemp("low-quality-world"))


# --- the reports mapping ----------------------------------------------------------------------


def test_research_reports_is_a_read_only_mapping_with_the_flags() -> None:
    reports = {"news": report("AAA", "news"), "quant": report("AAA", "quant")}
    view = ResearchReports(reports, low_quality=frozenset({"news"}))
    assert isinstance(view, Mapping)
    assert dict(view) == reports and list(view) == ["news", "quant"] and len(view) == 2
    assert view.low_quality == frozenset({"news"})
    assert ResearchReports(reports).low_quality == frozenset()
    with pytest.raises(TypeError):
        view["news"] = None  # type: ignore[index]
    reports["other"] = report("AAA", "other")  # the view keeps its own copy
    assert "other" not in view
    with pytest.raises(ValueError, match="quant_x"):
        ResearchReports(reports, low_quality=frozenset({"quant_x"}))


# --- the graph --------------------------------------------------------------------------------


def _seen_team(flagged: frozenset[str], *, wrap: bool = True) -> tuple[ResearchTeam, dict]:
    """The stub team, its analysts answering `AnalystResult` (flagged per `flagged`) when
    `wrap`, plain reports otherwise; what the debate and the Director were given."""
    stubs = stub_team()
    seen: dict[str, Any] = {}

    def analyst(name: str) -> Any:
        def run(t: ResearchTask) -> Any:
            out = stubs.analysts[name](t)
            return AnalystResult(report=out, low_quality=name in flagged) if wrap else out

        return run

    def debate(t: ResearchTask, reports: Mapping[str, AnalystReport]) -> DebateTranscript:
        seen["debate"] = reports
        return stubs.debate(t, reports)

    def director(
        t: ResearchTask, reports: Mapping[str, AnalystReport], d: DebateTranscript
    ) -> InvestmentThesis:
        seen["director"] = reports
        return stubs.director(t, reports, d)

    team = ResearchTeam(
        analysts={name: analyst(name) for name in stubs.analysts},
        debate=debate,
        director=director,
    )
    return team, seen


def test_the_flags_reach_the_debate_and_the_director() -> None:
    team, seen = _seen_team(frozenset({"news"}))
    out = build_research_subgraph(team).invoke(INPUT)
    assert out["errors"] == []
    for node in ("debate", "director"):
        given = seen[node]
        assert isinstance(given, ResearchReports)
        assert given.low_quality == frozenset({"news"})
        assert all(isinstance(r, AnalystReport) for r in given.values())
    # the fund state keeps plain reports, as before
    assert all(isinstance(r, AnalystReport) for r in out["reports"]["AAA"].values())


@pytest.mark.parametrize("wrap", [True, False])
def test_reports_that_passed_carry_no_flag(wrap: bool) -> None:
    team, seen = _seen_team(frozenset(), wrap=wrap)
    out = build_research_subgraph(team).invoke(INPUT)
    plain, _ = _seen_team(frozenset(), wrap=False)
    assert out == build_research_subgraph(plain).invoke(INPUT)
    assert seen["debate"].low_quality == frozenset() == seen["director"].low_quality


def test_a_wrapper_with_a_wrong_report_still_drops_the_symbol() -> None:
    stubs = stub_team()
    team = ResearchTeam(
        analysts={
            **stubs.analysts,
            "news": lambda t: AnalystResult(report=report("BBB", "news"), low_quality=False),
        },
        debate=stubs.debate,
        director=stubs.director,
    )
    out = build_research_subgraph(team).invoke(INPUT)
    [error] = out["errors"]
    assert error.node == "news" and "ticker" in error.message


# --- the slots --------------------------------------------------------------------------------


class FlaggingAgent(FakeAgent):
    """A `FakeAgent` whose run ends `low_quality`."""

    def run(self, ctx: Any) -> Any:
        out = super().run(ctx)
        return SimpleNamespace(output=out.output, low_quality=True)


def test_an_analyst_slot_keeps_the_agents_low_quality_flag(world) -> None:  # type: ignore[no-untyped-def]
    flagged = analyst_slot(FlaggingAgent("news_analyst"), views(world))(task())
    passed = analyst_slot(FakeAgent("news_analyst"), views(world))(task())
    assert isinstance(flagged, AnalystResult) and flagged.low_quality
    assert isinstance(passed, AnalystResult) and not passed.low_quality
    assert flagged.report == passed.report


def _protocol_spy(cfg: Any) -> tuple[DebateProtocol, list[dict]]:
    protocol = DebateProtocol(LLMGateway(debaters(), cfg), config=cfg, traces=TraceStore())
    given: list[dict] = []
    real_run = protocol.run

    def spy(*args: Any, **kwargs: Any) -> Any:
        given.append(kwargs)
        return real_run(*args, **kwargs)

    protocol.run = spy  # type: ignore[method-assign]
    return protocol, given


def test_the_debate_slot_passes_the_flags_of_reports_and_outlook(world) -> None:  # type: ignore[no-untyped-def]
    from debate_world import outlook

    cfg = config()
    protocol, given = _protocol_spy(cfg)
    reports = ResearchReports(
        {"fundamental_analyst": report("AAA", "fundamental_analyst")},
        low_quality=frozenset({"fundamental_analyst"}),
    )

    def flagged_outlook(view: Any) -> Any:
        return SimpleNamespace(output=outlook(view.day), low_quality=True)

    out = debate_slot(protocol, views(world), outlook=flagged_outlook)(task(), reports)
    assert given[0]["low_quality"] == frozenset({"fundamental_analyst", "macro"})
    assert given[0]["outlook"] == outlook(DAY)
    assert out.discounted_inputs == ("fundamental_analyst", "macro")


def test_the_debate_slot_with_plain_inputs_flags_nothing(world) -> None:  # type: ignore[no-untyped-def]
    from debate_world import outlook

    cfg = config()
    protocol, given = _protocol_spy(cfg)
    reports = {"fundamental_analyst": report("AAA", "fundamental_analyst")}
    out = debate_slot(protocol, views(world), outlook=lambda v: outlook(v.day))(task(), reports)
    assert given[0]["low_quality"] == frozenset()
    assert out.discounted_inputs == ()


def test_the_teams_outlook_keeps_the_macro_flag(world) -> None:  # type: ignore[no-untyped-def]
    class FlaggedMacro(FakeMacro):
        def get(self, view: Any, *, regime: object = None, memory: object = None) -> Any:
            out = super().get(view, regime=regime, memory=memory)
            return SimpleNamespace(output=out.output, low_quality=True)

    cfg = config()
    team = research_team(
        world.clean,
        LLMGateway(debaters(), cfg),
        config=cfg,
        macro=FlaggedMacro(),  # type: ignore[arg-type]
    )
    out = team.debate(task(), {"fundamental_analyst": report("AAA", "fundamental_analyst")})
    assert out.discounted_inputs == ("macro",)
