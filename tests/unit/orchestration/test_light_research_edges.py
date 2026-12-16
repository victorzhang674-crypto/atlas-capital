"""Stage 40 Task 10 (mutation testing, part 9): the edges of the lightweight research path that
the mutants of `light_research.py` showed untested: the flags merged per symbol (and a conflict
refused), the de-duplication done by the graph itself, the subgraph drawn in the mermaid chart,
the empty-team message, and every keyword `light_research_team` passes to its agents."""

import sys
from pathlib import Path
from typing import Any

import pytest

_AGENTS = Path(__file__).resolve().parents[1] / "agents"
if str(_AGENTS) not in sys.path:
    sys.path.append(str(_AGENTS))

from agent_world import World, build_agent_world  # noqa: E402
from graph_world import DAY, Spy  # noqa: E402

from atlas.agents.prompting import PromptRegistry  # noqa: E402
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.audit import AuditLog  # noqa: E402
from atlas.core.clock import SimClock  # noqa: E402
from atlas.core.config import AtlasConfig  # noqa: E402
from atlas.core.errors import OrchestrationError  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.orchestration.light_research import (  # noqa: E402
    LIGHT_ANALYST_CLASSES,
    LIGHT_ANALYSTS,
    LightTeam,
    build_light_research_graph,
    light_research_team,
    merge_flags,
)
from atlas.orchestration.team import DayInputs  # noqa: E402


def test_flags_of_one_symbol_from_both_sides_are_merged() -> None:
    left = {"AAA": {"news_analyst": False}, "BBB": {"news_analyst": True}}
    right = {"AAA": {"quant_analyst": True}}
    assert merge_flags(left, right) == {
        "AAA": {"news_analyst": False, "quant_analyst": True},
        "BBB": {"news_analyst": True},
    }
    assert left == {"AAA": {"news_analyst": False}, "BBB": {"news_analyst": True}}  # untouched


def test_a_conflicting_flag_is_refused() -> None:
    with pytest.raises(OrchestrationError):
        merge_flags({"AAA": {"news_analyst": False}}, {"AAA": {"news_analyst": True}})


def _graph(s: Spy) -> Any:
    return build_light_research_graph(LightTeam(analysts=s.team().analysts), max_concurrency=4)


def test_the_compiled_graph_researches_a_repeated_symbol_once() -> None:
    s = Spy(LIGHT_ANALYSTS)
    out = _graph(s).compile().invoke({"as_of": DAY, "symbols": ["AAA", "BBB", "AAA"]})
    assert sorted(s.calls) == sorted((sym, n) for sym in ("AAA", "BBB") for n in LIGHT_ANALYSTS)
    assert sorted(out["reports"]) == ["AAA", "BBB"]


def test_the_mermaid_chart_draws_the_analysts_inside_the_subgraph() -> None:
    chart = _graph(Spy(LIGHT_ANALYSTS)).mermaid()
    for name in (*LIGHT_ANALYSTS, "join", "publish"):
        assert name in chart


def test_the_mermaid_chart_draws_the_fan_out_to_the_subgraph_and_collect() -> None:
    # Without the conditional edge's path map LangGraph still routes the `Send`s, but the chart
    # loses the fan-out and draws `prepare` straight to the end (part 11, run 2 m38 / m41).
    lines = {line.strip() for line in _graph(Spy(LIGHT_ANALYSTS)).mermaid().splitlines()}
    assert {
        "__start__ --> prepare;",
        "prepare -.-> collect;",
        "prepare -.-> research\\3a__start__;",
        "research\\3a__end__ --> collect;",
        "collect --> __end__;",
    } <= lines
    assert "prepare --> __end__;" not in lines


def test_an_empty_team_says_so() -> None:
    with pytest.raises(ValueError, match=r"^a light research team needs at least one analyst$"):
        LightTeam(analysts={})


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return build_agent_world(tmp_path_factory.mktemp("light-edges"))


def test_every_agent_gets_the_teams_keywords(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cfg = AtlasConfig.model_validate({"agents": {"evidence_repair_retries": 0}})
    gateway = LLMGateway(FakeLLM(), cfg)
    prompts, traces = PromptRegistry(), TraceStore()
    audit, clock = AuditLog(tmp_path / "audit.jsonl"), SimClock(DAY)
    built: dict[str, Any] = {}
    for cls in LIGHT_ANALYST_CLASSES:
        init = cls.__init__

        def spy_init(self: Any, *args: Any, _init: Any = init, **kwargs: Any) -> None:
            _init(self, *args, **kwargs)
            built[self.name] = self

        monkeypatch.setattr(cls, "__init__", spy_init)
    inputs = DayInputs.from_lake(world.clean, cfg, size=1)
    light_research_team(
        world.clean,
        gateway,
        config=cfg,
        prompts=prompts,
        traces=traces,
        audit=audit,
        clock=clock,
        inputs=inputs,
    )
    assert tuple(sorted(built)) == tuple(sorted(LIGHT_ANALYSTS))
    for agent in built.values():
        assert agent._gateway is gateway and agent._settings is cfg.agents
        assert agent._prompts is prompts and agent._traces is traces
        assert agent._audit is audit and agent._clock is clock


def test_the_team_reads_its_day_inputs_from_the_lake_on_the_config(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atlas.orchestration import light_research as light_module

    seen: list[tuple[Any, Any]] = []
    real = DayInputs.from_lake

    def from_lake(lake: Any, config: Any, **kwargs: Any) -> DayInputs:
        seen.append((lake, config))
        return real(lake, config, **kwargs)

    monkeypatch.setattr(light_module.DayInputs, "from_lake", staticmethod(from_lake))
    cfg = AtlasConfig.model_validate({"agents": {"evidence_repair_retries": 0}})
    light_research_team(world.clean, LLMGateway(FakeLLM(), cfg), config=cfg)
    assert seen == [(world.clean, cfg)]
    given = DayInputs.from_lake(world.clean, cfg, size=1)
    seen.clear()
    light_research_team(world.clean, LLMGateway(FakeLLM(), cfg), config=cfg, inputs=given)
    assert seen == []  # given inputs are used as they are
