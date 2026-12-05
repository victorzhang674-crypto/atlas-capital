"""Stage 36 Task 8: the Research Director agent with FakeLLM (plan D5, D6): the prompt (evidence
items, transcript with labels and balance, last close, metric catalog, config limits, lessons
and own episodes recalled point in time, the prior thesis and its review on a re-run), the
checks with their repair turn, the input checks and the prompt version."""

from datetime import UTC, date, datetime
from typing import Any

import pytest
from agent_helpers import StepClock
from debate_world import claim, entry, transcript, turn
from fundamental_world import FundamentalWorld
from thesis_helpers import T0, make_thesis

from atlas.agents.context import AgentContext
from atlas.agents.debate.render import prompt_transcript
from atlas.agents.director import MEMORY_QUERY, REQUIRED_INPUTS, ResearchDirector
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.thesis.context import kill_context, latest_close, metric_catalog
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.thesis.review import review
from atlas.agents.trace import TraceStore
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types import (
    AnalystReport,
    Catalyst,
    DebatePhase,
    Direction,
    ReturnDistribution,
    Signal,
)
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest

SYMBOL = "BBB"
DAY = date(2024, 3, 1)
CONFIG = AtlasConfig()


def make_report(
    analyst: str = "fundamental", summary: str = "Margins are widening."
) -> AnalystReport:
    return AnalystReport(
        ticker=SYMBOL,
        as_of=DAY,
        analyst=analyst,
        summary=summary,
        signals=(
            Signal(name="valuation", direction=Direction.LONG, strength=0.6, evidence_ids=("x:1",)),
        ),
        risks=("thin float",),
        confidence=0.7,
    )


REPORTS = {
    "fundamental": make_report("fundamental"),
    "technical": make_report("technical", "The trend is up."),
    "news": make_report("news", "Coverage is upbeat."),
}


def debate(bull: int = 3, bear: int = 1):  # type: ignore[no-untyped-def]
    from debate_world import BEAR as BEAR_ROLE
    from debate_world import BULL as BULL_ROLE

    ent = (
        entry(
            1,
            DebatePhase.OPENING,
            turn(BULL_ROLE, claim("Margins widen.", "rpt:fundamental:summary")),
        ),
        entry(
            1,
            DebatePhase.OPENING,
            turn(BEAR_ROLE, claim("Valuation is rich.", "rpt:technical:summary")),
        ),
    )
    t = transcript(ent, bull=bull, bear=bear)
    return t.model_copy(update={"ticker": SYMBOL, "as_of": DAY})


def agent(fake: FakeLLM, config: AtlasConfig = CONFIG) -> ResearchDirector:
    return ResearchDirector(LLMGateway(fake, config), config=config, traces=TraceStore())


def run_ctx(fworld: FundamentalWorld, memory: AgentMemory | None = None, **kw: Any) -> AgentContext:
    inputs: dict[str, Any] = {"symbol": SYMBOL, "reports": REPORTS, "debate": debate()}
    inputs.update(kw)
    return AgentContext(fworld.view("clean", DAY), memory=memory, inputs=inputs)


def close_of(fworld: FundamentalWorld) -> float:
    return latest_close(fworld.view("clean", DAY), SYMBOL)


def good_draft(fworld: FundamentalWorld, **over: Any) -> DirectorDraft:
    close = close_of(fworld)
    fields: dict[str, Any] = {
        "direction": Direction.LONG,
        "exp_return": ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        "horizon_days": 40,
        "conviction": 0.6,
        "catalysts": (Catalyst(description="Q2 results", expected_date=date(2024, 5, 1)),),
        "kill_criteria": (f"price_below({close * 0.85:.2f})", "drawdown_from_entry(0.12)"),
        "evidence": (
            "rpt:fundamental:summary",
            "rpt:technical:summary",
            "rpt:news:summary",
        ),
        "rationale": "Margins widen and the trend is up [E:rpt:fundamental:summary].",
    }
    fields.update(over)
    return DirectorDraft(**fields)


def user_text(request: ProviderRequest) -> str:
    return request.messages[1].content


def system_text(request: ProviderRequest) -> str:
    return request.messages[0].content


def test_the_director(fworld: FundamentalWorld) -> None:
    assert (ResearchDirector.name, ResearchDirector.tier) == ("research_director", "deep")
    assert ResearchDirector.tools == ()
    assert ResearchDirector.output_schema is DirectorDraft
    assert ResearchDirector.prompt_template == "director.j2"
    assert agent(FakeLLM()).prompt_version == "director.j2@v1|"
    assert REQUIRED_INPUTS == ("symbol", "reports", "debate")


def test_latest_close_is_the_last_known_bar(fworld: FundamentalWorld) -> None:
    view = fworld.view("clean", DAY)
    bars = view.prices([SYMBOL], 5)
    expected = float(bars[bars["symbol"] == SYMBOL]["close"].iloc[-1])
    assert latest_close(view, SYMBOL) == pytest.approx(expected)
    dirty = fworld.view("dirty", DAY)  # holds later bars: never visible
    assert latest_close(dirty, SYMBOL) == pytest.approx(expected)
    with pytest.raises(DataError, match="ZZZ"):
        latest_close(view, "ZZZ")


def test_the_prompt(fworld: FundamentalWorld) -> None:
    fake = FakeLLM({"research_director": good_draft(fworld)})
    out = agent(fake).run(run_ctx(fworld))
    assert not out.low_quality and out.output == good_draft(fworld)
    (request,) = fake.calls
    user, system = user_text(request), system_text(request)
    view = fworld.view("clean", DAY)
    assert request.tier == "deep" and request.metadata["agent"] == "research_director"
    assert "Write the investment thesis on BBB as of 2024-03-01" in user
    for ident in ("rpt:fundamental:summary", "rpt:technical:sig:valuation", "rpt:news:risk:1"):
        assert f"[E:{ident}]" in user
    assert "fundamental on BBB, confidence 0.7: Margins are widening." in user
    assert prompt_transcript(debate().entries).splitlines()[0] in user
    assert "BULL1.1 [strength 0.5; cites rpt:fundamental:summary]: Margins widen." in user
    assert "Balance +0.50" in user and "bull 3" in user and "bear 1" in user
    assert f"{close_of(fworld):.2f}" in user
    for metric in metric_catalog(view, SYMBOL):
        assert metric in user
    assert "(no memories)" in user
    assert "prior thesis" not in user.lower()
    assert "You are the Research Director" in system
    # the limits are the config numbers
    for text in (
        "at most 6",
        "at least 3",
        "0.01",
        "1.5",
        "0.005",
        "0.35",
        "0.6",
        "0.3",
        "126",
        "1200",
    ):
        assert text in system
    assert "price_below" in system and "drawdown_from_entry" in system


def test_the_limits_in_the_prompt_follow_the_config(fworld: FundamentalWorld) -> None:
    cfg = AtlasConfig.model_validate(
        {
            "agents": {
                "director": {"max_kill_criteria": 4, "min_evidence": 5, "max_horizon_days": 90}
            }
        }
    )
    fake = FakeLLM({"research_director": good_draft(fworld)})
    agent(fake, cfg).run(run_ctx(fworld))
    system = system_text(fake.calls[0])
    assert "at most 4" in system and "at least 5" in system and "90" in system
    assert "at most 6" not in system


def test_an_outlook_adds_macro_items(fworld: FundamentalWorld) -> None:
    from debate_world import outlook

    fake = FakeLLM({"research_director": good_draft(fworld)})
    agent(fake).run(run_ctx(fworld, outlook=outlook(DAY)))
    assert "[E:rpt:macro:outlook]" in user_text(fake.calls[0])


def test_lessons_and_own_episodes_are_recalled_point_in_time(fworld: FundamentalWorld) -> None:
    cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    lesson = "BBB research: stops tighter than 10% were hit by noise."
    later = "BBB research: a lesson written after the as-of must not show."
    other = "A lesson of another agent that must not show."
    episode = "BBB debate: balance +0.4, bull ahead on margins."
    memory.add_lesson("research_director", lesson, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    memory.add_lesson("research_director", later, created_at=datetime(2024, 3, 5, tzinfo=UTC))
    memory.add_lesson("bull_debater", other, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    memory.record_episode(
        "research_director",
        episode,
        {"direction": "LONG"},
        created_at=datetime(2024, 2, 5, tzinfo=UTC),
        symbol=SYMBOL,
    )
    fake = FakeLLM({"research_director": good_draft(fworld)})
    agent(fake, cfg).run(run_ctx(fworld, memory))
    user = user_text(fake.calls[0])
    assert lesson in user and episode in user
    assert later not in user and other not in user
    assert MEMORY_QUERY.format(symbol=SYMBOL).startswith("investment thesis on BBB")


def test_memory_k_zero_recalls_nothing(fworld: FundamentalWorld) -> None:
    cfg = AtlasConfig.model_validate(
        {
            "agents": {
                "memory": {"embedder": "hash", "min_similarity": 0.0},
                "director": {"memory_k": 0},
            }
        }
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    memory.add_lesson(
        "research_director", "BBB lesson", created_at=datetime(2024, 2, 1, tzinfo=UTC)
    )
    fake = FakeLLM({"research_director": good_draft(fworld)})
    agent(fake, cfg).run(run_ctx(fworld, memory))
    assert "BBB lesson" not in user_text(fake.calls[0])
    assert "(no memories)" in user_text(fake.calls[0])


def prior_and_review(fworld: FundamentalWorld):  # type: ignore[no-untyped-def]
    close = close_of(fworld)
    prior = make_thesis(
        ticker=SYMBOL,
        as_of=date(2024, 2, 1),
        kill_criteria=(f"price_below({close * 0.7:.2f})", "event_occurred(earnings)"),
        horizon_days=40,
    )
    registry = ThesisRegistry(clock=StepClock(T0))
    record = registry.publish(
        prior, entry_price=close * 0.9, entry_day=date(2024, 2, 1), review_due=None, run_id=None
    )
    view = fworld.view("clean", DAY)
    ctx = kill_context(
        view,
        SYMBOL,
        direction=Direction.LONG,
        entry_price=record.entry_price,
        entry_day=record.entry_day,
    )
    report = review(record, ctx, config=CONFIG.agents.director, calendar=TradingCalendar())
    return record, report


def test_a_rerun_shows_the_prior_thesis_and_its_review(fworld: FundamentalWorld) -> None:
    record, report = prior_and_review(fworld)
    fake = FakeLLM({"research_director": good_draft(fworld, changes_from_prior="Raised the stop.")})
    out = agent(fake).run(run_ctx(fworld, prior=record, review=report))
    assert not out.low_quality
    user = user_text(fake.calls[0])
    assert "prior thesis" in user.lower()
    assert record.thesis.id in user
    assert "entered 2024-02-01" in user
    for text in record.thesis.kill_criteria:
        assert text in user
    assert "review" in user.lower()
    assert report.detail in user or "no trigger" in user


def test_a_rerun_must_say_what_changed(fworld: FundamentalWorld) -> None:
    record, report = prior_and_review(fworld)
    fake = FakeLLM(
        {
            ("research_director", "round-1"): good_draft(fworld),
            ("research_director", "output_repair"): good_draft(
                fworld, changes_from_prior="Moved the stop up."
            ),
        }
    )
    out = agent(fake).run(run_ctx(fworld, prior=record, review=report))
    assert len(fake.calls) == 2 and not out.low_quality
    assert "changes_from_prior must say what changed" in fake.calls[1].messages[-1].content
    assert out.output.changes_from_prior == "Moved the stop up."


def test_a_bad_draft_gets_one_repair_turn(fworld: FundamentalWorld) -> None:
    fake = FakeLLM(
        {
            ("research_director", "round-1"): good_draft(fworld, conviction=0.95),
            ("research_director", "output_repair"): good_draft(fworld),
        }
    )
    out = agent(fake).run(run_ctx(fworld))
    assert not out.low_quality and out.output == good_draft(fworld)
    assert "conviction 0.95 is above 0.65" in fake.calls[1].messages[-1].content


def test_problems_left_make_the_thesis_low_quality_and_cap_its_conviction(
    fworld: FundamentalWorld,
) -> None:
    stubborn = good_draft(
        fworld, conviction=0.95, kill_criteria=("drawdown_from_entry(0.12)", "nonsense")
    )
    fake = FakeLLM({"research_director": stubborn})
    out = agent(fake).run(run_ctx(fworld))
    cap = CONFIG.agents.low_quality_confidence_cap
    assert out.low_quality and out.trace.status == "low_quality"
    assert out.output.conviction == pytest.approx(min(0.95, cap))
    assert any("nonsense" in p for p in out.problems)


def test_the_debate_balance_decides_the_conviction_limit(fworld: FundamentalWorld) -> None:
    fake = FakeLLM({"research_director": good_draft(fworld, conviction=0.6)})
    level = run_ctx(fworld, debate=debate(bull=1, bear=1))  # balance 0: cap 0.35
    out = agent(fake).run(level)
    assert out.low_quality and any("conviction 0.60 is above 0.35" in p for p in out.problems)


def test_a_citing_note_lifts_the_limits(fworld: FundamentalWorld) -> None:
    note = "The bear case ignores the buyback [E:rpt:fundamental:summary]."
    draft = good_draft(fworld, conviction=0.9, divergence_note=note)
    out = agent(FakeLLM({"research_director": draft})).run(
        run_ctx(fworld, debate=debate(bull=1, bear=3))
    )
    assert not out.low_quality


def test_inputs_are_checked_before_any_call(fworld: FundamentalWorld) -> None:
    fake = FakeLLM({"research_director": good_draft(fworld)})
    director = agent(fake)
    for key in REQUIRED_INPUTS:
        inputs = {"symbol": SYMBOL, "reports": REPORTS, "debate": debate()}
        del inputs[key]
        with pytest.raises(ConfigError, match=key):
            director.run(AgentContext(fworld.view("clean", DAY), inputs=inputs))
    with pytest.raises(ConfigError, match="DebateTranscript"):
        director.run(run_ctx(fworld, debate="no debate"))
    with pytest.raises(ConfigError, match="ticker"):
        director.run(run_ctx(fworld, debate=debate().model_copy(update={"ticker": "AAA"})))
    with pytest.raises(ConfigError, match="prior"):
        director.run(run_ctx(fworld, review=object()))  # a review without a prior thesis
    assert fake.calls == []


def test_the_draft_has_no_identity(fworld: FundamentalWorld) -> None:
    out = agent(FakeLLM({"research_director": good_draft(fworld)})).run(run_ctx(fworld))
    assert not hasattr(out.output, "ticker") and not hasattr(out.output, "id")
    fields = set(DirectorDraft.model_fields)
    assert {"id", "ticker", "as_of", "status"}.isdisjoint(fields)


def test_a_prior_thesis_must_be_an_active_one_on_the_symbol(fworld: FundamentalWorld) -> None:
    # Stage 36 Task 14 (coverage): a prior thesis on another ticker, or one already finished,
    # is refused before any model call.
    record, report = prior_and_review(fworld)
    fake = FakeLLM({"research_director": good_draft(fworld)})
    director = agent(fake)
    message = f"{director.name}: prior must be an ACTIVE thesis on {SYMBOL}"
    other = record.__class__(**{**record.__dict__, "thesis": make_thesis(ticker="AAA")})
    with pytest.raises(ConfigError) as caught:
        director.run(run_ctx(fworld, prior=other, review=report))
    assert str(caught.value) == message
    registry = ThesisRegistry(clock=StepClock(T0))
    registry.publish(
        record.thesis, entry_price=100.0, entry_day=record.entry_day, review_due=None, run_id=None
    )
    closed = registry.close(record.thesis.id, "sold", day=date(2024, 2, 20))
    with pytest.raises(ConfigError) as caught:
        director.run(run_ctx(fworld, prior=closed, review=report))
    assert str(caught.value) == message
    assert fake.calls == []


def test_a_prior_thesis_without_a_known_close_is_refused(
    fworld: FundamentalWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The prompt states the last close in the prior thesis' share basis; with no bar known the
    # Director cannot be asked (fail safe: no new thesis, no call).
    record, report = prior_and_review(fworld)
    fake = FakeLLM({"research_director": good_draft(fworld)})
    real = DataView.prices
    monkeypatch.setattr(
        DataView, "prices", lambda self, symbols, lookback: real(self, symbols, lookback).iloc[0:0]
    )
    director = agent(fake)
    with pytest.raises(ConfigError) as caught:
        director.run(run_ctx(fworld, prior=record, review=report))
    assert str(caught.value) == f"{director.name}: no close known for {SYMBOL} on {DAY}"
    assert fake.calls == []
