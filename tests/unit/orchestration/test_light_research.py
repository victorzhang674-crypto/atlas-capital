"""Stage 40 Task 5: the lightweight research path (plan R7, D6).

One reduced subgraph per symbol: the news, quant and technical analysts in parallel, then
`join`; no debate and no Director. The fan-out over the symbols has Stage 28's concurrency
bound and error policy: a failing analyst (or a report on the wrong ticker or day) drops only
its symbol, recorded as a `NodeError`. `light_research_team` puts the three real (quick-tier)
analysts on the Stage 35 slots."""

import sys
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

_AGENTS = Path(__file__).resolve().parents[1] / "agents"
if str(_AGENTS) not in sys.path:
    sys.path.append(str(_AGENTS))

from agent_world import World, build_agent_world  # noqa: E402
from graph_world import DAY, Spy, barrier_hook, raiser, report  # noqa: E402

from atlas.agents.context import AgentContext  # noqa: E402
from atlas.agents.memory import AgentMemory, HashEmbedder  # noqa: E402
from atlas.agents.research import NewsAnalyst, QuantAnalyst, TechnicalAnalyst  # noqa: E402
from atlas.core.config import AtlasConfig  # noqa: E402
from atlas.core.errors import CacheMiss, DataError, LookAheadError, OrchestrationError  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.orchestration import AnalystResult, ResearchReports, ResearchTask  # noqa: E402
from atlas.orchestration import light_research as light_module  # noqa: E402
from atlas.orchestration.light_research import (  # noqa: E402
    LIGHT_ANALYST_CLASSES,
    LIGHT_ANALYSTS,
    LightResearch,
    LightResearchGraph,
    LightTeam,
    build_light_research_graph,
    light_research_team,
)
from atlas.orchestration.team import DayInputs  # noqa: E402

SYMBOLS = ["AAA", "BBB", "CCC"]


def spy(**kwargs: Any) -> Spy:
    return Spy(LIGHT_ANALYSTS, **kwargs)


def graph_of(s: Spy, limit: int = 4) -> LightResearchGraph:
    return build_light_research_graph(LightTeam(analysts=s.team().analysts), max_concurrency=limit)


# --- the roster and the team ------------------------------------------------------------------


def test_the_roster_is_the_news_quant_and_technical_analysts() -> None:
    assert LIGHT_ANALYSTS == ("news_analyst", "quant_analyst", "technical_analyst")
    assert (NewsAnalyst, QuantAnalyst, TechnicalAnalyst) == LIGHT_ANALYST_CLASSES
    assert all(cls.tier == "quick" for cls in LIGHT_ANALYST_CLASSES)


@pytest.mark.parametrize(
    ("names", "needle"),
    [
        ((), "at least one analyst"),
        (("News",), "must match"),
        (("join",), "must match"),
        (("publish",), "must match"),
        (("research",), "must match"),
    ],
)
def test_a_light_team_refuses_bad_rosters(names: tuple[str, ...], needle: str) -> None:
    with pytest.raises(ValueError, match=needle):
        LightTeam(analysts={name: (lambda task: None) for name in names})


def test_a_light_team_is_read_only() -> None:
    analysts = {"news_analyst": lambda task: None}
    team = LightTeam(analysts=analysts)
    analysts["other"] = lambda task: None
    assert tuple(team.analysts) == ("news_analyst",)
    with pytest.raises(TypeError):
        team.analysts["x"] = lambda task: None  # type: ignore[index]


# --- the graph --------------------------------------------------------------------------------


def test_the_subgraph_has_the_analysts_and_join_but_no_debate_or_director() -> None:
    graph = graph_of(spy())
    nodes = set(graph.compile().get_graph(xray=1).nodes)
    names = {node.split(":")[-1] for node in nodes}
    assert {*LIGHT_ANALYSTS, "join", "publish", "prepare", "collect"} <= names
    assert not names & {"debate", "director"}
    assert "debate" not in graph.mermaid() and "director" not in graph.mermaid()


def test_each_symbol_gets_its_three_reports_in_roster_order() -> None:
    s = spy()
    out = graph_of(s).run(SYMBOLS, DAY)
    assert isinstance(out, LightResearch)
    assert out.day == DAY
    assert tuple(out.reports) == tuple(SYMBOLS)  # the order the symbols were given
    for symbol in SYMBOLS:
        reports = out.reports[symbol]
        assert isinstance(reports, ResearchReports)
        assert tuple(reports) == LIGHT_ANALYSTS
        assert all(r.ticker == symbol and r.as_of == DAY for r in reports.values())
        assert reports.low_quality == frozenset()
        assert sorted(s.calls_of(symbol)) == sorted(LIGHT_ANALYSTS)
    assert out.failed == {} and out.errors == () and out.integrity_errors == ()


def test_the_three_analysts_of_a_symbol_run_in_parallel() -> None:
    hook = barrier_hook(3)
    s = spy(hooks={("AAA", name): hook for name in LIGHT_ANALYSTS})
    out = graph_of(s, limit=3).run(["AAA"], DAY)
    assert out.failed == {} and tuple(out.reports) == ("AAA",)


def test_a_low_quality_report_is_kept_with_its_flag() -> None:
    s = spy(outputs={("AAA", "quant_analyst"): lambda r: AnalystResult(report=r, low_quality=True)})
    out = graph_of(s).run(["AAA", "BBB"], DAY)
    assert out.reports["AAA"].low_quality == frozenset({"quant_analyst"})
    assert out.reports["BBB"].low_quality == frozenset()
    assert tuple(out.reports["AAA"]) == LIGHT_ANALYSTS


def test_a_failing_analyst_drops_only_its_symbol() -> None:
    s = spy(hooks={("BBB", "news_analyst"): raiser(DataError("no news for BBB"))})
    out = graph_of(s).run(SYMBOLS, DAY)
    assert tuple(out.reports) == ("AAA", "CCC")
    (error,) = out.failed["BBB"]
    assert (error.node, error.symbol, error.kind) == ("news_analyst", "BBB", "DataError")
    assert "no news for BBB" in error.message
    assert out.errors == (error,) and out.integrity_errors == ()


@pytest.mark.parametrize(
    "replace",
    [
        lambda r: r.model_copy(update={"ticker": "ZZZ"}),
        lambda r: r.model_copy(update={"as_of": date(2024, 2, 29)}),
        lambda r: r.model_copy(update={"analyst": "someone_else"}),
        lambda r: "not a report",
    ],
    ids=["ticker", "day", "analyst", "type"],
)
def test_a_wrong_report_drops_its_symbol(replace: Any) -> None:
    s = spy(outputs={("AAA", "technical_analyst"): replace})
    out = graph_of(s).run(["AAA", "BBB"], DAY)
    assert tuple(out.reports) == ("BBB",)
    assert [e.node for e in out.failed["AAA"]] == ["technical_analyst"]


@pytest.mark.parametrize("exc", [LookAheadError("peek"), CacheMiss("not recorded", key="k")])
def test_an_integrity_error_is_recorded_as_such(exc: Exception) -> None:
    s = spy(hooks={("AAA", "quant_analyst"): raiser(exc)})
    out = graph_of(s).run(["AAA", "BBB"], DAY)
    assert tuple(out.reports) == ("BBB",)
    assert [e.kind for e in out.integrity_errors] == [type(exc).__name__]


def test_an_empty_list_researches_nothing() -> None:
    s = spy()
    out = graph_of(s).run([], DAY)
    assert out.reports == {} and out.failed == {} and s.calls == []


def test_a_duplicate_symbol_is_researched_once() -> None:
    s = spy()
    out = graph_of(s).run(["AAA", "BBB", "AAA"], DAY)
    assert tuple(out.reports) == ("AAA", "BBB")
    assert len(s.calls_of("AAA")) == len(LIGHT_ANALYSTS)


@pytest.mark.parametrize(
    ("symbols", "day", "needle"),
    [
        (["AAA", "bad symbol!"], DAY, "invalid symbol"),
        (["AAA"], datetime(2024, 3, 1, tzinfo=UTC), "must be a date"),
        (["AAA"], "2024-03-01", "must be a date"),
    ],
)
def test_malformed_inputs_are_refused(symbols: list[str], day: Any, needle: str) -> None:
    s = spy()
    with pytest.raises(OrchestrationError, match=needle):
        graph_of(s).run(symbols, day)
    assert s.calls == []


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_the_limit_caps_agent_calls_and_symbols_in_flight(limit: int) -> None:
    s = spy(hold_seconds=0.01)
    graph = graph_of(s, limit)
    assert graph.max_concurrency == limit
    out = graph.run([*SYMBOLS, "DDD"], DAY)
    assert len(out.reports) == 4 and out.failed == {}
    assert len(s.calls) == 4 * len(LIGHT_ANALYSTS)
    assert 1 <= s.peak_calls <= limit
    assert s.peak_symbols <= limit


@pytest.mark.parametrize("bad", [0, -1])
def test_max_concurrency_must_be_positive(bad: int) -> None:
    with pytest.raises(ValueError, match="max_concurrency"):
        graph_of(spy(), bad)


def test_the_run_is_untraced_and_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    real = light_module.invoke_untraced

    def recording(app: Any, inputs: Any, config: Any, **kwargs: Any) -> Any:
        calls.append(config)
        return real(app, inputs, config, **kwargs)

    monkeypatch.setattr(light_module, "invoke_untraced", recording)
    s = spy(hooks={("BBB", "news_analyst"): raiser(DataError("x"))})
    with capture_logs() as logs:
        graph_of(s, 2).run(["AAA", "BBB"], DAY)
    assert [c["max_concurrency"] for c in calls] == [2]
    (done,) = [e for e in logs if e["event"] == "light_research_done"]
    assert done["as_of"] == "2024-03-01" and done["queued"] == 2
    assert done["researched"] == 1 and done["dropped"] == ["BBB"]


def test_the_result_is_read_only() -> None:
    out = graph_of(spy()).run(["AAA"], DAY)
    with pytest.raises(TypeError):
        out.reports["BBB"] = out.reports["AAA"]  # type: ignore[index]
    with pytest.raises(TypeError):
        out.failed["BBB"] = ()  # type: ignore[index]


# --- the real team ----------------------------------------------------------------------------


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return build_agent_world(tmp_path_factory.mktemp("light-world"))


def config() -> AtlasConfig:
    return AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )


def test_light_research_team_wires_the_three_real_analysts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The technical analyst gets the day's regime, the quant analyst the day's `QuantInputs`,
    the news analyst the symbol only; every run gets the team's memory and the shared view."""
    from atlas.orchestration import team as team_module

    monkeypatch.setattr(team_module, "regime_at", lambda view: f"regime {view.day}")
    monkeypatch.setattr(team_module, "load_quant_inputs", lambda lake, view: f"quant {view.day}")
    seen: dict[str, tuple[Any, AgentContext]] = {}

    def fake_run(self: Any, ctx: AgentContext) -> Any:
        seen[self.name] = (self, ctx)
        return SimpleNamespace(
            output=report(ctx.inputs["symbol"], self.name, day=ctx.view.day), low_quality=False
        )

    for cls in LIGHT_ANALYST_CLASSES:
        monkeypatch.setattr(cls, "run", fake_run)
    cfg = config()
    gateway = LLMGateway(FakeLLM(), cfg)
    memory = AgentMemory(HashEmbedder(), config=cfg)
    inputs = DayInputs.from_lake(world.clean, cfg, size=1)
    team = light_research_team(world.clean, gateway, config=cfg, memory=memory, inputs=inputs)
    assert isinstance(team, LightTeam) and tuple(team.analysts) == LIGHT_ANALYSTS
    for slot in team.analysts.values():
        slot(ResearchTask(symbol="AAA", as_of=DAY))
    assert tuple(sorted(seen)) == tuple(sorted(LIGHT_ANALYSTS))
    assert {name: dict(ctx.inputs) for name, (_, ctx) in seen.items()} == {
        "news_analyst": {"symbol": "AAA"},
        "quant_analyst": {"symbol": "AAA", "quant": "quant 2024-03-01"},
        "technical_analyst": {"symbol": "AAA", "regime": "regime 2024-03-01"},
    }
    for agent, ctx in seen.values():
        assert agent._gateway is gateway and agent._settings is cfg.agents
        assert ctx.memory is memory and ctx.view is inputs.views(DAY)


def test_light_research_team_runs_on_the_defaults(world: World) -> None:
    team = light_research_team(world.clean, LLMGateway(FakeLLM(), AtlasConfig()))
    assert tuple(team.analysts) == LIGHT_ANALYSTS
