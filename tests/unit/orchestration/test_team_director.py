"""Stage 36 Task 9: the Director slot of the research team (plan D7, D10): it publishes version 1
and then a revision under the same id, emits the prediction, records exactly one memory episode
(last, at the decision cutoff), publishes and records nothing when the draft fails its checks, is
idempotent on a resumed task, finishes a thesis its review kills, and runs in the research graph."""

import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest

_AGENTS = Path(__file__).resolve().parents[1] / "agents"
for _path in (str(_AGENTS), str(_AGENTS / "debate"), str(_AGENTS / "thesis")):
    if _path not in sys.path:
        sys.path.append(_path)

from agent_helpers import StepClock  # noqa: E402
from agent_world import World, build_agent_world  # noqa: E402
from debate_world import BEAR, BULL, claim, entry, outlook, transcript, turn  # noqa: E402
from graph_world import report  # noqa: E402
from thesis_helpers import T0, make_thesis  # noqa: E402

from atlas.agents.director import (  # noqa: E402
    ResearchDirector,
    episode_id_for,
    thesis_id_for,
)
from atlas.agents.memory import AgentMemory, HashEmbedder  # noqa: E402
from atlas.agents.thesis.context import latest_close  # noqa: E402
from atlas.agents.thesis.draft import DirectorDraft  # noqa: E402
from atlas.agents.thesis.prediction import prediction_id_for  # noqa: E402
from atlas.agents.thesis.registry import ThesisRegistry  # noqa: E402
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.calendar import TradingCalendar  # noqa: E402
from atlas.core.config import AtlasConfig  # noqa: E402
from atlas.core.errors import ThesisError  # noqa: E402
from atlas.core.types import (  # noqa: E402
    DebatePhase,
    DebateTranscript,
    Direction,
    ReturnDistribution,
    ThesisStatus,
)
from atlas.data.view import DataView  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.orchestration import ResearchTask, ResearchTeam, build_research_graph  # noqa: E402
from atlas.orchestration.stubs import stub_debate  # noqa: E402
from atlas.orchestration.team import director_slot  # noqa: E402

DAY = date(2024, 3, 1)
NEXT = date(2024, 3, 4)
ANALYSTS = ("fundamental_analyst", "technical_analyst", "news_analyst")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> World:
    return build_agent_world(tmp_path_factory.mktemp("director-world"))


def config() -> AtlasConfig:
    return AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )


def views(world: World) -> Callable[[date], DataView]:
    return lambda day: world.view("clean", day)


def task(symbol: str = "AAA", day: date = DAY) -> ResearchTask:
    return ResearchTask(symbol=symbol, as_of=day)


def reports(symbol: str = "AAA", day: date = DAY) -> dict[str, Any]:
    return {name: report(symbol, name, day=day) for name in ANALYSTS}


def debate(symbol: str = "AAA", day: date = DAY, bull: int = 3, bear: int = 1) -> DebateTranscript:
    ent = (
        entry(1, DebatePhase.OPENING, turn(BULL, claim("Margins widen.", "rpt:x:summary"))),
        entry(1, DebatePhase.OPENING, turn(BEAR, claim("Valuation is rich.", "rpt:y:summary"))),
    )
    return transcript(ent, bull=bull, bear=bear).model_copy(update={"ticker": symbol, "as_of": day})


def draft(world: World, **over: Any) -> DirectorDraft:
    close = latest_close(world.view("clean", DAY), "AAA")
    fields: dict[str, Any] = {
        "direction": Direction.LONG,
        "exp_return": ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        "horizon_days": 40,
        "conviction": 0.6,
        "kill_criteria": (f"price_below({close * 0.85:.2f})", "drawdown_from_entry(0.12)"),
        "evidence": tuple(f"rpt:{name}:summary" for name in ANALYSTS),
        "rationale": "Margins widen and the trend is up [E:rpt:fundamental_analyst:summary].",
    }
    fields.update(over)
    return DirectorDraft(**fields)


class Setup:
    """A Director slot on the test world with its registry, memory and fake model."""

    def __init__(self, world: World, *, output: DirectorDraft, **kw: Any) -> None:
        self.cfg = config()
        self.fake = FakeLLM({"research_director": output})
        self.registry: ThesisRegistry = kw.pop("registry", None) or ThesisRegistry(
            clock=StepClock(T0)
        )
        self.memory = kw.pop("memory", None) or AgentMemory(HashEmbedder(), config=self.cfg)
        agent = ResearchDirector(
            LLMGateway(self.fake, self.cfg), config=self.cfg, traces=TraceStore()
        )
        self.slot = director_slot(
            agent,
            views(world),
            self.registry,
            memory=self.memory,
            config=self.cfg,
            **kw,
        )

    def episodes(self) -> list[Any]:
        return list(self.memory.store.all_episodes())


def test_the_slot_publishes_version_one(world: World) -> None:
    s = Setup(world, output=draft(world))
    thesis = s.slot(task(), reports(), debate())
    assert thesis.id == thesis_id_for("AAA", DAY)
    assert (thesis.ticker, thesis.as_of, thesis.status) == ("AAA", DAY, ThesisStatus.ACTIVE)
    assert thesis.direction is Direction.LONG and thesis.conviction == 0.6
    record = s.registry.current("AAA")
    assert record is not None and record.thesis == thesis and record.version == 1
    assert record.entry_day == DAY
    assert record.entry_price == pytest.approx(latest_close(world.view("clean", DAY), "AAA"))
    assert record.review_due == date(2024, 3, 12)  # AAA reports before the horizon ends (04-29)
    assert TradingCalendar().offset(DAY, 40) == date(2024, 4, 29)
    assert record.note.startswith("Margins widen and the trend is up")
    assert record.run_id is None


def test_the_identity_is_the_codes_not_the_models(world: World) -> None:
    s = Setup(world, output=draft(world))
    thesis = s.slot(task(), reports(), debate())
    assert thesis.id == thesis_id_for("AAA", DAY)
    assert thesis_id_for("AAA", DAY) != thesis_id_for("BBB", DAY)
    assert thesis_id_for("AAA", DAY) != thesis_id_for("AAA", NEXT)
    assert thesis_id_for("AAA", DAY) == thesis_id_for("AAA", DAY)


def test_kill_criteria_are_stored_in_canonical_form(world: World) -> None:
    close = latest_close(world.view("clean", DAY), "AAA")
    level = f"{close * 0.85:.2f}"
    s = Setup(
        world,
        output=draft(
            world, kill_criteria=(f" price_below( {level}0 ) ", "drawdown_from_entry(0.120)")
        ),
    )
    thesis = s.slot(task(), reports(), debate())
    assert thesis.kill_criteria == (f"price_below({float(level):g})", "drawdown_from_entry(0.12)")


def test_the_prediction_is_emitted_for_the_version(world: World) -> None:
    s = Setup(world, output=draft(world))
    thesis = s.slot(task(), reports(), debate())
    (pred,) = s.registry.predictions(thesis.id)
    assert pred.id == prediction_id_for(thesis.id, 1)
    assert pred.source_agent == "research_director" and pred.target == "AAA"
    assert pred.horizon_days == 40 and pred.forecast.returns == thesis.exp_return
    assert pred.made_at == world.view("clean", DAY).as_of.cutoff  # the decision moment
    assert 0.02 <= pred.forecast.confidence <= 0.98


def test_exactly_one_episode_is_recorded_at_the_cutoff(world: World) -> None:
    s = Setup(world, output=draft(world))
    thesis = s.slot(task(), reports(), debate())
    (episode,) = s.episodes()
    assert episode.agent == "research_director" and episode.symbol == "AAA"
    assert episode.created_at == world.view("clean", DAY).as_of.cutoff
    assert "balance +0.50" in episode.situation_text
    assert "Bull strongest: Margins widen." in episode.situation_text
    assert dict(episode.decision) == {
        "direction": "LONG",
        "conviction": 0.6,
        "horizon_days": 40,
        "thesis_id": thesis.id,
        "version": 1,
    }


def test_a_revision_keeps_the_id_and_the_entry(world: World) -> None:
    registry = ThesisRegistry(clock=StepClock(T0))
    first = Setup(world, output=draft(world), registry=registry)
    v1 = first.slot(task(), reports(), debate())
    second = Setup(
        world,
        output=draft(
            world, conviction=0.5, changes_from_prior="Kept the stop; lowered conviction."
        ),
        registry=registry,
        memory=first.memory,
    )
    v2 = second.slot(task(day=NEXT), reports(day=NEXT), debate(day=NEXT))
    assert v2.id == v1.id and v2.as_of == NEXT and v2.conviction == 0.5
    record = registry.current("AAA")
    assert record is not None and record.version == 2
    assert (record.entry_day, record.entry_price) == (DAY, registry.history(v1.id)[0].entry_price)
    assert "Changes from the prior thesis: Kept the stop; lowered conviction." in record.note
    user = second.fake.calls[0].messages[1].content
    assert "Prior thesis on AAA" in user and v1.id in user
    assert "Review on 2024-03-04" in user
    assert {p.id for p in registry.predictions(v1.id)} == {
        prediction_id_for(v1.id, 1),
        prediction_id_for(v1.id, 2),
    }
    assert len(first.episodes()) == 2  # shared memory: one episode per published version


def test_a_resumed_task_writes_once(world: World) -> None:
    s = Setup(world, output=draft(world))
    first = s.slot(task(), reports(), debate())
    again = s.slot(task(), reports(), debate())
    assert again == first
    assert len(s.fake.calls) == 1  # the model is not asked again
    assert len(s.registry.history(first.id)) == 1
    assert len(s.registry.predictions()) == 1 and len(s.episodes()) == 1


def test_the_episode_is_named_after_the_thesis_version(world: World) -> None:
    s = Setup(world, output=draft(world))
    thesis = s.slot(task(), reports(), debate())
    (episode,) = s.episodes()
    assert episode.id == episode_id_for(thesis.id, 1)
    assert episode_id_for(thesis.id, 1) != episode_id_for(thesis.id, 2)
    assert episode_id_for(thesis.id, 1) == episode_id_for(thesis.id, 1)
    assert episode_id_for(thesis.id, 1).startswith("epi_")


class _CrashOnce:
    """Wraps a method so that its first call raises, as a process killed mid-run would."""

    def __init__(self, method: Callable[..., Any]) -> None:
        self.method, self.calls = method, 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.calls == 1:
            raise KeyboardInterrupt("killed")
        return self.method(*args, **kwargs)


def test_a_crash_before_the_episode_is_completed_on_resume(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit A1: publish and prediction done, killed before the episode. The resumed task must
    # write the missing episode (once), with no second model call and no second version.
    s = Setup(world, output=draft(world))
    monkeypatch.setattr(s.memory, "record_episode", _CrashOnce(s.memory.record_episode))
    with pytest.raises(KeyboardInterrupt):
        s.slot(task(), reports(), debate())
    published = s.registry.current("AAA")
    assert published is not None and s.episodes() == []
    again = s.slot(task(), reports(), debate())
    assert again == published.thesis and len(s.fake.calls) == 1
    (episode,) = s.episodes()
    assert episode.id == episode_id_for(again.id, 1)
    assert episode.created_at == world.view("clean", DAY).as_of.cutoff
    assert dict(episode.decision)["version"] == 1
    assert len(s.registry.history(again.id)) == 1 and len(s.registry.predictions()) == 1
    s.slot(task(), reports(), debate())  # a third run writes nothing more
    assert len(s.episodes()) == 1 and len(s.registry.predictions()) == 1


def test_a_crash_before_the_prediction_is_completed_on_resume(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = Setup(world, output=draft(world))
    monkeypatch.setattr(s.registry, "add_prediction", _CrashOnce(s.registry.add_prediction))
    with pytest.raises(KeyboardInterrupt):
        s.slot(task(), reports(), debate())
    assert s.registry.predictions() == () and s.episodes() == []
    again = s.slot(task(), reports(), debate())
    (pred,) = s.registry.predictions(again.id)
    assert pred.id == prediction_id_for(again.id, 1)
    assert pred.made_at == world.view("clean", DAY).as_of.cutoff
    assert len(s.episodes()) == 1 and len(s.fake.calls) == 1


def test_a_draft_that_fails_its_checks_publishes_and_records_nothing(world: World) -> None:
    bad = draft(world, conviction=0.95)  # above the 0.65 a +0.50 balance supports
    s = Setup(world, output=bad)
    with pytest.raises(ThesisError, match=r"conviction 0\.95"):
        s.slot(task(), reports(), debate())
    assert s.registry.current("AAA") is None
    assert s.registry.predictions() == ()
    assert s.episodes() == []
    assert len(s.fake.calls) == 2  # the first answer and the one repair turn


def test_an_unparseable_criterion_that_survives_is_refused(world: World) -> None:
    s = Setup(world, output=draft(world, kill_criteria=("drawdown_from_entry(0.12)", "it breaks")))
    with pytest.raises(ThesisError, match="it breaks"):
        s.slot(task(), reports(), debate())
    assert s.registry.current("AAA") is None and s.episodes() == []


def test_a_thesis_the_review_kills_is_finished_and_a_new_one_starts(world: World) -> None:
    registry = ThesisRegistry(clock=StepClock(T0))
    close = latest_close(world.view("clean", DAY), "AAA")
    old = make_thesis(
        ticker="AAA",
        as_of=date(2024, 2, 1),
        kill_criteria=(f"price_below({close * 2:.2f})",),  # already hit: the stock is far below
    )
    registry.publish(
        old, entry_price=close, entry_day=date(2024, 2, 1), review_due=None, run_id=None
    )
    s = Setup(world, output=draft(world), registry=registry)
    new = s.slot(task(), reports(), debate())
    assert registry.get(old.id).status is ThesisStatus.INVALIDATED  # type: ignore[union-attr]
    assert new.id == thesis_id_for("AAA", DAY) != old.id
    assert registry.current("AAA").version == 1  # type: ignore[union-attr]
    assert "Prior thesis" not in s.fake.calls[0].messages[1].content


def test_a_thesis_past_its_horizon_expires_and_a_new_one_starts(world: World) -> None:
    registry = ThesisRegistry(clock=StepClock(T0))
    close = latest_close(world.view("clean", DAY), "AAA")
    old = make_thesis(
        ticker="AAA",
        as_of=date(2023, 12, 1),
        horizon_days=10,
        kill_criteria=("price_below(1)",),
    )
    registry.publish(
        old, entry_price=close, entry_day=date(2023, 12, 1), review_due=None, run_id=None
    )
    s = Setup(world, output=draft(world), registry=registry)
    s.slot(task(), reports(), debate())
    assert registry.get(old.id).status is ThesisStatus.EXPIRED  # type: ignore[union-attr]


def test_a_thesis_newer_than_the_day_is_refused(world: World) -> None:
    registry = ThesisRegistry(clock=StepClock(T0))
    newer = make_thesis(ticker="AAA", as_of=date(2024, 4, 1), kill_criteria=("price_below(1)",))
    registry.publish(
        newer, entry_price=100.0, entry_day=date(2024, 4, 1), review_due=None, run_id=None
    )
    s = Setup(world, output=draft(world), registry=registry)
    with pytest.raises(ThesisError, match="newer"):
        s.slot(task(), reports(), debate())
    assert s.fake.calls == []


def test_the_days_outlook_reaches_the_director(world: World) -> None:
    asked: list[date] = []

    def outlook_of(view: DataView) -> Any:
        asked.append(view.day)
        return outlook(view.day)

    s = Setup(world, output=draft(world), outlook=outlook_of)
    s.slot(task(), reports(), debate())
    assert asked == [DAY]
    assert "[E:rpt:macro:outlook]" in s.fake.calls[0].messages[1].content


def test_without_a_memory_no_episode_is_written(world: World) -> None:
    cfg = config()
    fake = FakeLLM({"research_director": draft(world)})
    registry = ThesisRegistry(clock=StepClock(T0))
    agent = ResearchDirector(LLMGateway(fake, cfg), config=cfg, traces=TraceStore())
    slot = director_slot(agent, views(world), registry, config=cfg)
    slot(task(), reports(), debate())
    assert registry.current("AAA") is not None


def test_a_graph_of_slots_publishes_for_each_symbol(world: World) -> None:
    flat = draft(
        world,
        direction=Direction.FLAT,
        exp_return=ReturnDistribution(p10=-0.04, p50=0.0, p90=0.04),
        conviction=0.3,
        kill_criteria=("price_below(1)", "price_above(1000000)"),
    )
    s = Setup(world, output=flat)
    team = ResearchTeam(
        analysts={name: (lambda t, n=name: report(t.symbol, n, day=t.as_of)) for name in ANALYSTS},
        debate=stub_debate,
        director=s.slot,
    )
    state = build_research_graph(team, max_concurrency=2).invoke(
        {"as_of": DAY, "research_queue": ["AAA", "BBB"]}
    )
    assert state.get("errors") in (None, [], ())
    assert sorted(state["theses"]) == ["AAA", "BBB"]
    for symbol, thesis in state["theses"].items():
        assert thesis.id == thesis_id_for(symbol, DAY)
        assert s.registry.current(symbol).thesis == thesis  # type: ignore[union-attr]
    assert len(s.episodes()) == 2 and len(s.registry.predictions()) == 2


def test_a_failing_director_drops_only_its_symbol(world: World) -> None:
    s = Setup(world, output=draft(world, conviction=0.99))
    team = ResearchTeam(
        analysts={name: (lambda t, n=name: report(t.symbol, n, day=t.as_of)) for name in ANALYSTS},
        debate=stub_debate,
        director=s.slot,
    )
    state = build_research_graph(team, max_concurrency=2).invoke(
        {"as_of": DAY, "research_queue": ["AAA"]}
    )
    assert state.get("theses") in (None, {})
    assert [e.symbol for e in state["errors"]] == ["AAA"]
    assert s.registry.current("AAA") is None
