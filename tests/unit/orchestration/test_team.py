"""Stage 35 Task 10: the real research team (plan D9). The roster is the five Stage 29-34
analysts under their own names; each analyst slot gives its agent the symbol and, where the
agent reads them, the day's regime (technical) and `QuantInputs` (quant); `DayCache` computes a
day's input once for every symbol and thread and re-raises a cached failure; the debate slot
runs the real protocol; a graph of slots drops only the failing symbol."""

import sys
import threading
import time
import traceback
from collections.abc import Callable
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs

_AGENTS = Path(__file__).resolve().parents[1] / "agents"
for _path in (str(_AGENTS), str(_AGENTS / "debate")):
    if _path not in sys.path:
        sys.path.append(_path)

from agent_world import World, build_agent_world  # noqa: E402
from debate_world import outlook  # noqa: E402
from graph_world import report  # noqa: E402

from atlas.agents.context import AgentContext  # noqa: E402
from atlas.agents.debate import DebateProtocol  # noqa: E402
from atlas.agents.memory import AgentMemory, HashEmbedder  # noqa: E402
from atlas.agents.research import (  # noqa: E402
    FundamentalAnalyst,
    NewsAnalyst,
    QuantAnalyst,
    SentimentAnalyst,
    TechnicalAnalyst,
)
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.config import AtlasConfig  # noqa: E402
from atlas.core.errors import ConfigError, DataError, LookAheadError  # noqa: E402
from atlas.core.types import (  # noqa: E402
    AnalystReport,
    Claim,
    DebateRole,
    DebateTranscript,
    DebateTurn,
    MacroOutlook,
)
from atlas.data.view import DataView  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.orchestration import (  # noqa: E402
    AnalystResult,
    ResearchTask,
    ResearchTeam,
    build_research_graph,
)
from atlas.orchestration import team as team_module  # noqa: E402
from atlas.orchestration.stubs import stub_director  # noqa: E402
from atlas.orchestration.team import (  # noqa: E402
    ANALYST_CLASSES,
    RESEARCH_ANALYSTS,
    DayCache,
    DayInputs,
    analyst_slot,
    debate_slot,
    research_team,
)

DAY = date(2024, 3, 1)
S = "rpt:fundamental_analyst:summary"


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return build_agent_world(tmp_path_factory.mktemp("team-world"))


def config(**debate: object) -> AtlasConfig:
    return AtlasConfig.model_validate(
        {"agents": {"debate": debate, "memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )


class FakeAgent:
    """An analyst stand-in: records each context and answers a report on the context's symbol
    (raising `DataError` for the symbols in `fail`)."""

    def __init__(self, name: str, *, fail: tuple[str, ...] = ()) -> None:
        self.name = name
        self.fail = fail
        self.contexts: list[AgentContext] = []
        self._lock = threading.Lock()

    def run(self, ctx: AgentContext) -> Any:
        with self._lock:
            self.contexts.append(ctx)
        symbol = ctx.inputs["symbol"]
        if symbol in self.fail:
            raise DataError(f"{self.name} has no data for {symbol}")
        return SimpleNamespace(
            output=report(symbol, self.name, day=ctx.view.day), low_quality=False
        )


def views(world: World) -> Callable[[date], DataView]:
    return lambda day: world.view("clean", day)


def task(symbol: str = "AAA", day: date = DAY) -> ResearchTask:
    return ResearchTask(symbol=symbol, as_of=day)


# --- the roster -------------------------------------------------------------------------------


def test_the_roster_is_the_five_research_analysts_under_their_own_names() -> None:
    assert RESEARCH_ANALYSTS == (
        "fundamental_analyst",
        "technical_analyst",
        "news_analyst",
        "sentiment_analyst",
        "quant_analyst",
    )
    assert (
        FundamentalAnalyst,
        TechnicalAnalyst,
        NewsAnalyst,
        SentimentAnalyst,
        QuantAnalyst,
    ) == ANALYST_CLASSES
    assert tuple(cls.name for cls in ANALYST_CLASSES) == RESEARCH_ANALYSTS


def test_research_team_wires_the_real_agents(world: World) -> None:
    cfg = config()
    team = research_team(world.clean, LLMGateway(FakeLLM(), cfg), config=cfg)
    assert isinstance(team, ResearchTeam)
    assert tuple(team.analysts) == RESEARCH_ANALYSTS
    assert team.director is not stub_director  # the real Research Director (Stage 36)
    assert team.director.__name__ == "director"
    # without a config the team runs on the defaults (mutation, Task 13)
    default = research_team(world.clean, LLMGateway(FakeLLM(), AtlasConfig()))
    assert tuple(default.analysts) == RESEARCH_ANALYSTS


# --- analyst slots ----------------------------------------------------------------------------


def test_an_analyst_slot_gives_its_agent_the_symbol_the_day_and_the_memory(world: World) -> None:
    agent = FakeAgent("news_analyst")
    memory = AgentMemory(HashEmbedder(), config=config())
    result = analyst_slot(agent, views(world), memory=memory)(task("BBB"))
    assert isinstance(result, AnalystResult) and not result.low_quality
    out = result.report
    assert isinstance(out, AnalystReport)
    assert (out.ticker, out.as_of, out.analyst) == ("BBB", DAY, "news_analyst")
    (ctx,) = agent.contexts
    assert dict(ctx.inputs) == {"symbol": "BBB"}
    assert ctx.view is world.view("clean", DAY)
    assert ctx.memory is memory


def test_a_slot_with_a_regime_and_quant_provider_passes_the_days_inputs(world: World) -> None:
    regime, quant = object(), object()
    asked: list[date] = []

    def regime_of(day: date) -> object:
        asked.append(day)
        return regime

    agent = FakeAgent("technical_analyst")
    analyst_slot(agent, views(world), regime=regime_of, quant=lambda day: quant)(task())  # type: ignore[arg-type]
    assert agent.contexts[0].inputs == {"symbol": "AAA", "regime": regime, "quant": quant}
    assert asked == [DAY]


def test_a_regime_data_error_leaves_the_regime_to_the_agent(world: World) -> None:
    """The technical analyst computes the regime itself when none is given and turns a
    `DataError` into a gap item (Stage 30): the slot keeps that documented path."""

    def broken(day: date) -> Any:
        raise DataError("benchmark has no bars")

    agent = FakeAgent("technical_analyst")
    with capture_logs() as logs:
        analyst_slot(agent, views(world), regime=broken)(task())
    assert dict(agent.contexts[0].inputs) == {"symbol": "AAA"}
    (warning,) = [log for log in logs if log["event"] == "team.regime_unavailable"]
    assert warning["log_level"] == "warning"
    assert warning["analyst"] == "technical_analyst"
    assert warning["day"] == "2024-03-01"
    assert "benchmark has no bars" in warning["error"]


@pytest.mark.parametrize("error", [LookAheadError("future row"), RuntimeError("bug")])
def test_any_other_regime_failure_fails_the_analyst(world: World, error: Exception) -> None:
    def broken(day: date) -> Any:
        raise error

    agent = FakeAgent("technical_analyst")
    with pytest.raises(type(error)):
        analyst_slot(agent, views(world), regime=broken)(task())
    assert agent.contexts == []


def test_a_quant_failure_fails_the_analyst(world: World) -> None:
    def broken(day: date) -> Any:
        raise DataError("risk model store unreadable")

    agent = FakeAgent("quant_analyst")
    with pytest.raises(DataError, match="risk model store"):
        analyst_slot(agent, views(world), quant=broken)(task())
    assert agent.contexts == []


# --- DayCache ---------------------------------------------------------------------------------


class Counter:
    """A compute function counting its calls per day (slow, so threads overlap)."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[date] = []
        self.fail = fail
        self._lock = threading.Lock()

    def __call__(self, day: date) -> tuple[str, date]:
        with self._lock:
            self.calls.append(day)
        time.sleep(0.02)
        if self.fail:
            raise DataError(f"no input on {day}")
        return ("input", day)


def test_day_cache_computes_once_per_day_across_threads() -> None:
    compute = Counter()
    cache = DayCache(compute, size=4, name="regime")
    days = [DAY, date(2024, 3, 4)]
    results: list[object] = []
    lock = threading.Lock()

    def worker(day: date) -> None:
        value = cache.get(day)
        with lock:
            results.append(value)

    threads = [threading.Thread(target=worker, args=(days[i % 2],)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(compute.calls) == days
    assert len(results) == 16
    assert {id(r) for r in results} == {id(cache.get(d)) for d in days}
    assert cache(DAY) is cache.get(DAY)
    assert len(cache) == 2 and cache.days() == (date(2024, 3, 4), DAY)  # DAY used last


def test_day_cache_keeps_the_most_recent_days() -> None:
    compute = Counter()
    cache = DayCache(compute, size=2, name="quant")
    d1, d2, d3 = date(2024, 3, 1), date(2024, 3, 4), date(2024, 3, 5)
    cache.get(d1)
    cache.get(d2)
    cache.get(d1)  # d1 used most recently: d2 goes first
    cache.get(d3)
    assert cache.days() == (d1, d3)
    assert d2 not in cache and d1 in cache
    cache.get(d2)
    assert compute.calls == [d1, d2, d3, d2]


def test_day_cache_caches_a_failure_and_reraises_it_with_its_own_traceback() -> None:
    compute = Counter(fail=True)
    cache = DayCache(compute, size=4, name="quant")
    depths = []
    for _ in range(3):
        with pytest.raises(DataError, match="no input on 2024-03-01") as info:
            cache.get(DAY)
        frames = traceback.extract_tb(info.value.__traceback__)
        depths.append(len(frames))
        # the computation's own frames: where the error was raised, under `get`
        assert frames[-1].name == "__call__" and "self._compute(day)" in str(frames[-2].line)
    assert compute.calls == [DAY]
    assert len(set(depths)) == 1  # re-raising does not pile up the consumers' frames


def test_day_cache_invalidate_forgets_a_day() -> None:
    compute = Counter(fail=True)
    cache = DayCache(compute, size=4, name="quant")
    with pytest.raises(DataError):
        cache.get(DAY)
    assert cache.invalidate(DAY) is True
    assert cache.invalidate(DAY) is False
    compute.fail = False
    assert cache.get(DAY) == ("input", DAY)
    assert compute.calls == [DAY, DAY]


@pytest.mark.parametrize("size", [0, -1, True, 2.0])
def test_day_cache_size_must_be_a_positive_integer(size: object) -> None:
    with pytest.raises(ConfigError, match="positive integer"):
        DayCache(Counter(), size=size, name="regime")  # type: ignore[arg-type]


def test_day_cache_logs_each_computation() -> None:
    cache = DayCache(Counter(), size=4, name="regime")
    with capture_logs() as logs:
        cache.get(DAY)
        cache.get(DAY)
    computed = [log for log in logs if log["event"] == "team.day_input_computed"]
    assert len(computed) == 1
    assert (computed[0]["input"], computed[0]["day"]) == ("regime", "2024-03-01")
    assert computed[0]["failed"] is False
    failing = DayCache(Counter(fail=True), size=4, name="quant")
    with capture_logs() as logs, pytest.raises(DataError):
        failing.get(DAY)
    (failed,) = [log for log in logs if log["event"] == "team.day_input_computed"]
    assert (failed["input"], failed["failed"]) == ("quant", True)


# --- DayInputs --------------------------------------------------------------------------------


def test_day_inputs_compute_the_regime_and_quant_inputs_once_per_day_from_shared_views(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, object, object]] = []

    def fake_regime(view: DataView) -> str:
        seen.append(("regime", view.day, None))
        return f"regime {view.day}"

    def fake_quant(lake: object, view: DataView) -> str:
        seen.append(("quant", view.day, lake))
        return f"quant {view.day}"

    monkeypatch.setattr(team_module, "regime_at", fake_regime)
    monkeypatch.setattr(team_module, "load_quant_inputs", fake_quant)
    cfg = config(day_inputs_cache_days=3)
    inputs = DayInputs.from_lake(world.clean, cfg)
    assert inputs.views.size == inputs.regime.size == inputs.quant.size == 3
    assert (inputs.views.name, inputs.regime.name, inputs.quant.name) == ("view", "regime", "quant")
    small = DayInputs.from_lake(world.clean, cfg, size=1)
    assert small.views.size == small.regime.size == small.quant.size == 1
    view = inputs.views(DAY)
    assert isinstance(view, DataView)
    assert (view.day, view.config) == (DAY, cfg)
    assert inputs.views(DAY) is view
    assert inputs.regime(DAY) == "regime 2024-03-01"
    assert inputs.quant(DAY) == "quant 2024-03-01"
    inputs.regime(DAY)
    inputs.quant(DAY)
    assert seen == [("regime", DAY, None), ("quant", DAY, world.clean)]


# --- the debate slot --------------------------------------------------------------------------


def one_claim(role: DebateRole) -> DebateTurn:
    return DebateTurn(
        speaker=role, claims=(Claim(text=f"{role} point", evidence_ids=(S,), strength=0.6),)
    )


def debaters() -> FakeLLM:
    return FakeLLM(
        {
            "bull_debater": one_claim(DebateRole.BULL),
            "bear_debater": one_claim(DebateRole.BEAR),
            "red_team": one_claim(DebateRole.RED_TEAM),
        }
    )


def test_the_debate_slot_runs_the_protocol_on_the_reports(world: World) -> None:
    cfg = config()
    fake = debaters()
    protocol = DebateProtocol(LLMGateway(fake, cfg), config=cfg, traces=TraceStore())
    reports = {"fundamental_analyst": report("AAA", "fundamental_analyst")}
    out = debate_slot(protocol, views(world))(task(), reports)
    assert isinstance(out, DebateTranscript)
    assert (out.ticker, out.as_of, len(out.entries)) == ("AAA", DAY, 7)
    assert "rpt:macro:outlook" not in out.evidence
    assert len(fake.calls) == 7


def test_the_debate_slot_passes_the_days_outlook_and_memory(world: World) -> None:
    cfg = config()
    fake = debaters()
    protocol = DebateProtocol(LLMGateway(fake, cfg), config=cfg, traces=TraceStore())
    asked: list[date] = []

    def outlook_of(view: DataView) -> MacroOutlook:
        asked.append(view.day)
        return outlook(DAY)

    memory = AgentMemory(HashEmbedder(), config=cfg)
    given: list[object] = []
    real_run = protocol.run

    def spy(*args: Any, **kwargs: Any) -> Any:
        given.append(kwargs["memory"])
        return real_run(*args, **kwargs)

    protocol.run = spy  # type: ignore[method-assign]
    reports = {"fundamental_analyst": report("AAA", "fundamental_analyst")}
    out = debate_slot(protocol, views(world), outlook=outlook_of, memory=memory)(task(), reports)
    assert "rpt:macro:outlook" in out.evidence
    assert asked == [DAY]
    assert given == [memory]


# --- a graph of slots -------------------------------------------------------------------------


def test_a_graph_of_slots_shares_the_days_inputs_and_drops_only_a_failing_symbol(
    world: World,
) -> None:
    cfg = config()
    regime = DayCache(Counter(), size=4, name="regime")
    quant = DayCache(Counter(), size=4, name="quant")
    agents = {
        "fundamental_analyst": FakeAgent("fundamental_analyst"),
        "technical_analyst": FakeAgent("technical_analyst"),
        "quant_analyst": FakeAgent("quant_analyst", fail=("CCC",)),
    }
    view_for = views(world)
    slots = {
        "fundamental_analyst": analyst_slot(agents["fundamental_analyst"], view_for),
        "technical_analyst": analyst_slot(agents["technical_analyst"], view_for, regime=regime),
        "quant_analyst": analyst_slot(agents["quant_analyst"], view_for, quant=quant),
    }
    protocol = DebateProtocol(LLMGateway(debaters(), cfg), config=cfg, traces=TraceStore())
    team = ResearchTeam(
        analysts=slots, debate=debate_slot(protocol, view_for), director=stub_director
    )
    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": ["AAA", "BBB", "CCC"]}
    )
    assert sorted(state["debates"]) == ["AAA", "BBB"]
    assert sorted(state["theses"]) == ["AAA", "BBB"]
    assert all(len(t.entries) == 7 for t in state["debates"].values())
    assert [e.symbol for e in state["errors"]] == ["CCC"]
    assert len(regime) == len(quant) == 1  # one computation each for the three symbols
    assert sorted(c.inputs["symbol"] for c in agents["technical_analyst"].contexts) == [
        "AAA",
        "BBB",
        "CCC",
    ]
    assert {id(c.inputs["regime"]) for c in agents["technical_analyst"].contexts} == {
        id(regime.get(DAY))
    }


def test_research_team_gives_each_real_analyst_its_inputs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wiring of `research_team`: the technical analyst gets the day's regime, the quant
    analyst the day's `QuantInputs`, the others the symbol only; each run once per symbol."""
    monkeypatch.setattr(team_module, "regime_at", lambda view: f"regime {view.day}")
    monkeypatch.setattr(team_module, "load_quant_inputs", lambda lake, view: f"quant {view.day}")
    seen: dict[str, dict[str, Any]] = {}

    def fake_run(self: Any, ctx: AgentContext) -> Any:
        seen[self.name] = dict(ctx.inputs)
        return SimpleNamespace(
            output=report(ctx.inputs["symbol"], self.name, day=ctx.view.day), low_quality=False
        )

    for cls in ANALYST_CLASSES:
        monkeypatch.setattr(cls, "run", fake_run)
    cfg = config()
    memory = AgentMemory(HashEmbedder(), config=cfg)
    team = research_team(world.clean, LLMGateway(FakeLLM(), cfg), config=cfg, memory=memory)
    for name, slot in team.analysts.items():
        assert slot(task()).report.analyst == name
    assert seen == {
        "fundamental_analyst": {"symbol": "AAA"},
        "technical_analyst": {"symbol": "AAA", "regime": "regime 2024-03-01"},
        "news_analyst": {"symbol": "AAA"},
        "sentiment_analyst": {"symbol": "AAA"},
        "quant_analyst": {"symbol": "AAA", "quant": "quant 2024-03-01"},
    }


def test_research_team_hands_its_services_to_every_analyst(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Mutation (Task 13): the gateway, config, prompts, traces, audit log and clock given to
    `research_team` reach all five analysts, every run gets the team's memory and the view of
    the given `DayInputs`, and the debate slot is named "debate" (its graph node)."""
    from atlas.agents.prompting import PromptRegistry
    from atlas.core.audit import AuditLog
    from atlas.core.clock import LiveClock

    monkeypatch.setattr(team_module, "regime_at", lambda view: f"regime {view.day}")
    monkeypatch.setattr(team_module, "load_quant_inputs", lambda lake, view: f"quant {view.day}")
    seen: dict[str, tuple[Any, AgentContext]] = {}

    def fake_run(self: Any, ctx: AgentContext) -> Any:
        seen[self.name] = (self, ctx)
        return SimpleNamespace(
            output=report(ctx.inputs["symbol"], self.name, day=ctx.view.day), low_quality=False
        )

    for cls in ANALYST_CLASSES:
        monkeypatch.setattr(cls, "run", fake_run)
    cfg = config(max_claims=3)
    gateway = LLMGateway(FakeLLM(), cfg)
    prompts, traces = PromptRegistry(), TraceStore()
    audit, clock = AuditLog(tmp_path / "audit.jsonl"), LiveClock()
    memory = AgentMemory(HashEmbedder(), config=cfg)
    inputs = DayInputs.from_lake(world.clean, cfg, size=1)
    team = research_team(
        world.clean,
        gateway,
        config=cfg,
        prompts=prompts,
        memory=memory,
        traces=traces,
        audit=audit,
        clock=clock,
        inputs=inputs,
    )
    for slot in team.analysts.values():
        slot(task())
    assert tuple(seen) == RESEARCH_ANALYSTS
    for agent, ctx in seen.values():
        assert agent._gateway is gateway and agent._settings is cfg.agents
        assert agent._prompts is prompts and agent._traces is traces
        assert agent._audit is audit and agent._clock is clock
        assert ctx.memory is memory and ctx.view is inputs.views(DAY)
    assert team.debate.__name__ == "debate"


class FakeMacro:
    """A `MacroOutlookCache` stand-in: records what each `get` was given."""

    def __init__(self) -> None:
        self.calls: list[tuple[date, object, object]] = []

    def get(self, view: DataView, *, regime: object = None, memory: object = None) -> Any:
        self.calls.append((view.day, regime, memory))
        return SimpleNamespace(output=outlook(view.day), low_quality=False)


@pytest.mark.parametrize("regime_fails", [False, True])
def test_research_team_gives_the_debate_the_days_macro_outlook(
    world: World, monkeypatch: pytest.MonkeyPatch, regime_fails: bool
) -> None:
    """`research_team(macro=...)`: the debate gets the day's outlook from the shared cache,
    which is given the day's regime (none when it cannot be computed for want of data: the
    economist then computes it itself) and the team's memory."""

    def regime_of(view: DataView) -> str:
        if regime_fails:
            raise DataError("no benchmark history")
        return f"regime {view.day}"

    monkeypatch.setattr(team_module, "regime_at", regime_of)
    cfg = config()
    memory = AgentMemory(HashEmbedder(), config=cfg)
    macro = FakeMacro()
    team = research_team(
        world.clean,
        LLMGateway(debaters(), cfg),
        config=cfg,
        memory=memory,
        macro=macro,  # type: ignore[arg-type]
    )
    with capture_logs() as logs:
        out = team.debate(task(), {"fundamental_analyst": report("AAA", "fundamental_analyst")})
    assert "rpt:macro:outlook" in out.evidence
    assert macro.calls == [(DAY, None if regime_fails else f"regime {DAY}", memory)]
    warnings = [log for log in logs if log["event"] == "team.regime_unavailable"]
    assert [w["analyst"] for w in warnings] == (["macro_economist"] if regime_fails else [])


def test_research_team_wires_the_debate(world: World) -> None:
    """Mutation (Task 13): without `macro` the debate gets no outlook; the debate saves its
    transcript to the team's store, writes its traces to the team's traces (it gets the team's
    services) and recalls lessons from the team's memory."""
    from datetime import UTC, datetime

    from atlas.agents.debate import DebateStore

    cfg = config()
    memory = AgentMemory(HashEmbedder(), config=cfg)
    lesson = "AAA bull debate lesson: buybacks held up last time."
    memory.add_lesson("bull_debater", lesson, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    fake, store, traces = debaters(), DebateStore(), TraceStore()
    team = research_team(
        world.clean,
        LLMGateway(fake, cfg),
        config=cfg,
        memory=memory,
        traces=traces,
        store=store,
    )
    out = team.debate(task(), {"fundamental_analyst": report("AAA", "fundamental_analyst")})
    assert out.evidence and not any(e.startswith("rpt:macro") for e in out.evidence)
    (stored,) = store.debates()
    assert stored.transcript == out
    assert {t.agent for t in traces.traces()} == {"bull_debater", "bear_debater", "red_team"}
    assert any(lesson in call.messages[1].content for call in fake.calls)


def test_day_cache_and_protocol_expose_their_settings() -> None:
    assert DayCache(Counter(), size=2, name="regime").name == "regime"
    cfg = config(max_claims=3)
    protocol = DebateProtocol(LLMGateway(FakeLLM(), cfg), config=cfg)
    assert protocol.settings == cfg.agents.debate and protocol.settings.max_claims == 3
