"""Stage 38 Task 8 (plan D6, R5, R7): the Fundamental L/S PM agent with FakeLLM: its evidence,
its prompt, its output checks and the repair turn."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pm_helpers import AGENT, CONFIG, decision, draft, pm_agent, settings, system_text, user_text
from pod_world import DAY, finish, make_thesis, registry_with, view_of

from atlas.agents.context import AgentContext
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodBook, PodPnLTracker
from atlas.agents.pods.fundamental_ls import (
    MEMORY_QUERY,
    FundamentalPM,
    PMAction,
    PMDecision,
    PMDraft,
    Slate,
    build_slate,
    pm_evidence,
    thesis_evidence_id,
)
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodMandate
from atlas.core.errors import ConfigError
from atlas.core.storage import Lake
from atlas.core.types import Catalyst, Direction, MacroOutlook, ThesisStatus
from atlas.llm import FakeLLM

CAL = TradingCalendar()
MANDATE = CONFIG.pods["fundamental_ls"].mandate
MEMBERS = frozenset({"AAPL", "MSFT", "NVDA", "JPM", "BAC", "XOM", "CVX", "PFE"})
SECTORS = {"AAPL": "Information Technology", "XOM": "Energy", "JPM": "Financials", "CVX": "Energy"}


def _world() -> tuple[ThesisRegistry, PodBook]:
    """AAPL long held (a hold), XOM short candidate, CVX long candidate, JPM held but its thesis
    INVALIDATED (a forced exit)."""
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6),
        make_thesis("XOM", Direction.SHORT, 0.7, p50=-0.05),
        make_thesis("CVX", Direction.LONG, 0.5),
        make_thesis("JPM", Direction.LONG, 0.5),
        notes={"XOM": "Refining margins fall [E:rpt:fundamental:summary]; demand is soft."},
    )
    finish(registry, "JPM", ThesisStatus.INVALIDATED)
    return registry, PodBook("fundamental_ls", DAY, {"AAPL": 0.03, "JPM": 0.02})


def _slate(registry: ThesisRegistry, book: PodBook, mandate: PodMandate = MANDATE) -> Slate:
    return build_slate(
        book,
        registry.active(as_of=DAY),
        {s: registry.current(s, as_of=DAY) for s in book.held},
        age_of=lambda written: len(CAL.sessions(written, DAY)) - 1 if written < DAY else 0,
        cfg=settings(),
        mandate=mandate,
        universe=MEMBERS,
        sectors=SECTORS,
        trust=1.0,
        sessions_per_year=252,
    )


def _ctx(lake: Lake, memory: AgentMemory | None = None, **overrides: Any) -> AgentContext:
    registry, book = _world()
    inputs: dict[str, Any] = {
        "slate": _slate(registry, book),
        "book": book,
        "pnl": None,
        "outlook": None,
        "mandate": MANDATE,
        "settings": settings(),
    }
    inputs.update(overrides)
    return AgentContext(view_of(lake), memory=memory, inputs=inputs)


def _good(registry: ThesisRegistry | None = None) -> PMDraft:
    registry = registry or _world()[0]
    return draft(
        decision(registry, "AAPL", PMAction.HOLD),
        decision(registry, "XOM", PMAction.OPEN),
        decision(registry, "CVX", PMAction.SKIP),
    )


def _outlook() -> MacroOutlook:
    return MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle; growth slowing.",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("recession",),
        asset_views=(),
        sector_tilts={"Energy": -0.4, "Information Technology": 0.3},
        risk_appetite=0.35,
        evidence=("macro:1",),
    )


class _Result:
    def __init__(self, output: MacroOutlook, low_quality: bool) -> None:
        self.output, self.low_quality = output, low_quality


# --- the agent -----------------------------------------------------------------------------------


def test_the_pm_agent() -> None:
    assert (FundamentalPM.name, FundamentalPM.tier, FundamentalPM.tools) == (AGENT, "deep", ())
    assert FundamentalPM.output_schema is PMDraft
    assert pm_agent(FakeLLM()).prompt_version == "pod_fundamental_ls.j2@v1|"


def test_the_prompt_version_goes_with_every_call(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake))
    assert fake.calls[0].metadata["prompt_version"] == "pod_fundamental_ls.j2@v1|"


def test_prepare_needs_its_inputs(pod_lake: Lake) -> None:
    ctx = _ctx(pod_lake)
    inputs = dict(ctx.inputs)
    del inputs["slate"]
    with pytest.raises(ConfigError, match=r"needs inputs \['slate'\]"):
        pm_agent(FakeLLM({AGENT: _good()})).run(AgentContext(ctx.view, inputs=inputs))


def test_the_evidence_is_the_theses_book_and_pnl_stamped_before_the_cutoff(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    out = pm_agent(fake).run(_ctx(pod_lake))
    registry, _ = _world()
    ids = {thesis_evidence_id(registry.current(t)) for t in ("AAPL", "XOM", "CVX")}  # type: ignore[arg-type]
    user = user_text(fake.calls[0])
    for evidence_id in ids | {"book:AAPL", "book:JPM", "pod:pnl"}:
        assert f"[E:{evidence_id}]" in user
    assert {e.id for e in out.evidence} == ids | {"pod:pnl"}  # what the answer cited
    cutoff = view_of(pod_lake).as_of.cutoff
    assert all(item.as_of < cutoff for item in out.evidence)
    # The thesis line carries its numbers, its kill criteria and its note without the
    # Director's citation tags (their ids are not shown here and must not be cited).
    assert "SHORT, conviction 0.70" in user
    assert "p10 -0.150, p50 -0.050, p90 +0.050" in user
    assert "kill criteria: drawdown_from_entry(0.12)" in user
    assert "Refining margins fall; demand is soft." in user
    assert "[E:rpt:fundamental:summary]" not in user
    assert "The pod holds AAPL long at 3.00% of NAV." in user
    assert "The pod has no P&L history yet." in user


def test_the_prompt_lists_choices_forced_exits_and_limits(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake))
    system, user = system_text(fake.calls[0]), user_text(fake.calls[0])
    registry, _ = _world()
    xom = thesis_evidence_id(registry.current("XOM"))  # type: ignore[arg-type]
    aapl = thesis_evidence_id(registry.current("AAPL"))  # type: ignore[arg-type]
    assert f"- XOM: SHORT, conviction 0.70, sector Energy, thesis 0 sessions old [E:{xom}]" in user
    assert "- AAPL: held long at 3.00% of NAV, thesis LONG, conviction 0.60" in user
    assert f"[E:{aapl}]" in user
    assert "- JPM: thesis INVALIDATED" in user  # forced exits, as information
    assert "OPEN or SKIP" in system and "HOLD or EXIT" in system
    assert "29 new names" in system and "at most 30 names" in system
    assert "same-sector long/short pairs first" in system
    assert "at most 1500 characters" in system
    assert f"Today is {DAY}" in system


def test_tilts_are_shown_with_a_sound_outlook(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake, outlook=_outlook()))
    user = user_text(fake.calls[0])
    assert "[E:macro:tilt:Energy]" in user and "Macro sector tilt for Energy: -0.40" in user
    assert "[E:macro:tilt:Information_Technology]" in user
    assert "Macro outlook: Late cycle; growth slowing. Risk appetite 0.35." in user


def test_a_low_quality_outlook_withholds_its_tilts(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake, outlook=_Result(_outlook(), True)))
    user, system = user_text(fake.calls[0]), system_text(fake.calls[0])
    assert "macro:tilt" not in user and "-0.40" not in user
    assert "failed its checks" in user and "unreliable" in user
    assert "withheld today" in system


def test_a_wrapped_sound_outlook_shows_its_tilts(pod_lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake, outlook=_Result(_outlook(), False)))
    assert "[E:macro:tilt:Energy]" in user_text(fake.calls[0])


def test_the_pods_pnl_is_shown(pod_lake: Lake) -> None:
    tracker = PodPnLTracker()
    tracker.mark(date(2024, 4, 29), Decimal("1000000"))
    pnl = tracker.mark(date(2024, 4, 30), Decimal("950000"))
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake).run(_ctx(pod_lake, pnl=pnl))
    assert "Pod P&L since inception -50,000; drawdown from its high-water mark -5.0%." in (
        user_text(fake.calls[0])
    )


def test_lessons_and_own_episodes_are_recalled_point_in_time(pod_lake: Lake) -> None:
    cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    lesson = "Pod lesson: shorts opened into earnings were stopped out."
    later = "Pod lesson written after the decision day."
    other = "A lesson of the Research Director."
    episode = "Pod decision: opened XOM short, skipped CVX."
    memory.add_lesson(AGENT, lesson, created_at=datetime(2024, 4, 1, tzinfo=UTC))
    memory.add_lesson(AGENT, later, created_at=datetime(2024, 5, 3, tzinfo=UTC))
    memory.add_lesson("research_director", other, created_at=datetime(2024, 4, 1, tzinfo=UTC))
    memory.record_episode(
        AGENT, episode, {"opened": ["XOM"]}, created_at=datetime(2024, 4, 2, tzinfo=UTC)
    )
    fake = FakeLLM({AGENT: _good()})
    pm_agent(fake, cfg).run(_ctx(pod_lake, memory))
    user = user_text(fake.calls[0])
    assert lesson in user and episode in user
    assert later not in user and other not in user
    assert MEMORY_QUERY.startswith("fundamental long/short pod decisions")


def test_memory_k_zero_recalls_nothing(pod_lake: Lake) -> None:
    cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    memory.add_lesson(AGENT, "A pod lesson.", created_at=datetime(2024, 4, 1, tzinfo=UTC))
    fake = FakeLLM({AGENT: _good()})
    no_memory = settings().model_copy(update={"memory_k": 0})
    pm_agent(fake, cfg).run(_ctx(pod_lake, memory, settings=no_memory))
    assert "A pod lesson." not in user_text(fake.calls[0])
    assert "(no memories)" in user_text(fake.calls[0])


# --- the output checks ---------------------------------------------------------------------------


def _problems(pod_lake: Lake, answer: PMDraft) -> list[str]:
    agent = pm_agent(FakeLLM())
    ctx = agent.prepare(_ctx(pod_lake))
    return list(agent.check_output(ctx, answer))


def test_a_complete_answer_has_no_problems(pod_lake: Lake) -> None:
    assert _problems(pod_lake, _good()) == []


def test_each_problem_is_named(pod_lake: Lake) -> None:
    registry, _ = _world()
    xom = decision(registry, "XOM", PMAction.OPEN)
    answer = draft(
        decision(registry, "AAPL", PMAction.OPEN),  # a hold: HOLD or EXIT only
        xom,
        xom.model_copy(update={"action": PMAction.SKIP}),  # twice
        PMDecision(ticker="PFE", action=PMAction.OPEN, reason="r", evidence_ids=("pod:pnl",)),
        PMDecision(ticker="JPM", action=PMAction.HOLD, reason="r", evidence_ids=("book:JPM",)),
        rationale="x" * 1501,
    )
    assert _problems(pod_lake, answer) == [
        "AAPL is a holding: its action must be HOLD or EXIT.",
        "XOM is decided more than once; give one decision per name.",
        "PFE is not a listed candidate or holding; decide only on listed names.",
        "JPM is not a listed candidate or holding; decide only on listed names.",
        "Decide on every listed name; missing: CVX.",
        "The rationale is longer than 1500 characters.",
    ]


def test_a_decision_must_cite_its_own_thesis(pod_lake: Lake) -> None:
    registry, _ = _world()
    cvx = thesis_evidence_id(registry.current("CVX"))  # type: ignore[arg-type]
    answer = draft(
        decision(registry, "AAPL", PMAction.HOLD),
        decision(registry, "XOM", PMAction.OPEN).model_copy(update={"evidence_ids": (cvx,)}),
        decision(registry, "CVX", PMAction.SKIP),
    )
    xom = thesis_evidence_id(registry.current("XOM"))  # type: ignore[arg-type]
    assert _problems(pod_lake, answer) == [f"The decision on XOM must cite its thesis, {xom}."]


def test_a_problem_gets_one_repair_turn(pod_lake: Lake) -> None:
    registry, _ = _world()
    incomplete = draft(decision(registry, "AAPL", PMAction.HOLD))
    fake = FakeLLM()
    fake.add(AGENT, None, incomplete, _good(registry))
    out = pm_agent(fake).run(_ctx(pod_lake))
    assert [c.metadata["step"] for c in fake.calls] == ["round-1", "output_repair"]
    assert "missing: CVX, XOM" in fake.calls[1].messages[-1].content
    assert out.low_quality is False and out.output == _good(registry)


def test_problems_left_after_the_repair_make_it_low_quality(pod_lake: Lake) -> None:
    registry, _ = _world()
    incomplete = draft(decision(registry, "AAPL", PMAction.HOLD))
    out = pm_agent(FakeLLM({AGENT: incomplete})).run(_ctx(pod_lake))
    assert out.low_quality is True
    assert out.problems == ("Decide on every listed name; missing: CVX, XOM.",)


def test_an_unknown_citation_is_a_problem_too(pod_lake: Lake) -> None:
    registry, _ = _world()
    bad = _good(registry).model_copy(update={"rationale": "See [E:rpt:fundamental:summary]."})
    out = pm_agent(FakeLLM({AGENT: bad})).run(_ctx(pod_lake))
    assert out.low_quality is True
    assert "rpt:fundamental:summary" in out.citations.unknown


def test_tilt_evidence_ids_are_slugs_of_the_sector_names() -> None:
    # From the mutation run (Task 10): sector names are free text in a `MacroOutlook`.
    registry, book = _world()
    outlook = _outlook().model_copy(
        update={"sector_tilts": {"Consumer (cyclical)": 0.1, "X-ray Tech X": 0.2, "???": -0.1}}
    )
    evidence, low_quality = pm_evidence(
        _slate(registry, book),
        book,
        outlook=outlook,
        pnl=None,
        stamp=datetime(2024, 4, 30, 12, tzinfo=UTC),
    )
    assert not low_quality
    assert sorted(e.id for e in evidence if e.id.startswith("macro:tilt:")) == [
        "macro:tilt:Consumer_cyclical",
        "macro:tilt:X-ray_Tech_X",
        "macro:tilt:unknown",
    ]


# --- from the mutation run, round 3 (Task 10): exact evidence, prompt inputs, boundaries ------

STAMP = datetime(2024, 4, 30, 12, tzinfo=UTC)


def _long_and_short_book() -> tuple[ThesisRegistry, PodBook]:
    registry, _ = _world()
    return registry, PodBook("fundamental_ls", DAY, {"AAPL": 0.03, "BAC": -0.015})


def test_every_evidence_item_has_its_id_source_text_and_stamp() -> None:
    registry, book = _long_and_short_book()
    evidence, low_quality = pm_evidence(
        _slate(registry, book), book, outlook=_outlook(), pnl=None, stamp=STAMP
    )
    theses = [thesis_evidence_id(registry.current(t)) for t in ("AAPL", "XOM", "CVX")]  # type: ignore[arg-type]
    assert not low_quality
    assert [(e.id, e.source) for e in evidence] == [
        *((i, "thesis_registry") for i in theses),
        ("book:AAPL", "pod_book"),
        ("book:BAC", "pod_book"),
        ("macro:outlook", "macro_outlook"),
        ("macro:tilt:Energy", "macro_outlook"),
        ("macro:tilt:Information_Technology", "macro_outlook"),
        ("pod:pnl", "pod_pnl"),
    ]
    assert [e.text for e in evidence[3:]] == [
        "The pod holds AAPL long at 3.00% of NAV.",
        "The pod holds BAC short at 1.50% of NAV.",
        "Macro outlook: Late cycle; growth slowing. Risk appetite 0.35.",
        "Macro sector tilt for Energy: -0.40 (-1 to +1).",
        "Macro sector tilt for Information Technology: +0.30 (-1 to +1).",
        "The pod has no P&L history yet.",
    ]
    assert all(e.as_of == STAMP for e in evidence)


def test_a_low_quality_outlook_is_one_item_that_says_so() -> None:
    registry, book = _world()
    evidence, low_quality = pm_evidence(
        _slate(registry, book), book, outlook=_Result(_outlook(), True), pnl=None, stamp=STAMP
    )
    macro = [e for e in evidence if e.id.startswith("macro:")]
    assert low_quality
    assert [(e.id, e.source, e.text) for e in macro] == [
        (
            "macro:outlook",
            "macro_outlook",
            "The macro outlook of the day failed its checks: its sector tilts and asset views "
            "are withheld. Its regime summary, unreliable: Late cycle; growth slowing.",
        )
    ]


def test_a_thesis_line_joins_its_catalysts_and_kill_criteria() -> None:
    registry = registry_with(
        make_thesis(
            "AAPL",
            Direction.LONG,
            0.6,
            catalysts=(Catalyst(description="Q2 earnings"), Catalyst(description="WWDC")),
            kill_criteria=("drawdown_from_entry(0.12)", "price_below(150)"),
        ),
        make_thesis("CVX", Direction.LONG, 0.6),
    )
    book = PodBook.empty("fundamental_ls", DAY)
    evidence, _ = pm_evidence(_slate(registry, book), book, outlook=None, pnl=None, stamp=STAMP)
    text = {e.id: e.text for e in evidence}
    aapl = text[thesis_evidence_id(registry.current("AAPL"))]  # type: ignore[arg-type]
    cvx = text[thesis_evidence_id(registry.current("CVX"))]  # type: ignore[arg-type]
    assert "; catalysts: Q2 earnings; WWDC; kill criteria: drawdown_from_entry(0.12); " in aapl
    assert aapl.endswith("; price_below(150). Rationale: Why AAPL:.")
    assert "; catalysts: none; kill criteria: drawdown_from_entry(0.12). Rationale: " in cvx


def test_prepare_keeps_the_run_and_stamps_the_evidence_just_before_the_cutoff(
    pod_lake: Lake,
) -> None:
    ctx = _ctx(pod_lake)
    agent = pm_agent(FakeLLM())
    prepared = agent.prepare(AgentContext(ctx.view, run_id="run-38", inputs=ctx.inputs))
    assert prepared.run_id == "run-38"
    cutoff = ctx.as_of.cutoff
    assert {e.as_of for e in prepared.inputs["evidence"]} == {cutoff - timedelta(microseconds=1)}


def test_the_prompt_inputs_name_sides_sectors_flips_and_slots(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6),
        make_thesis("BAC", Direction.SHORT, 0.6),
        make_thesis("XOM", Direction.SHORT, 0.7, p50=-0.05),
        make_thesis("PFE", Direction.LONG, 0.6),
    )
    book = PodBook("fundamental_ls", DAY, {"AAPL": 0.03, "BAC": -0.02})
    one_name = MANDATE.model_copy(update={"max_names": 1})  # two holds: no slot, not -1
    ctx = _ctx(pod_lake, slate=_slate(registry, book), book=book, mandate=one_name)
    agent = pm_agent(FakeLLM())
    inputs = agent.prompt_inputs(agent.prepare(ctx))

    def eid(ticker: str) -> str:
        return thesis_evidence_id(registry.current(ticker))  # type: ignore[arg-type]

    assert inputs["candidates"] == [
        {
            "ticker": "XOM",
            "direction": "SHORT",
            "conviction": 0.7,
            "sector": "Energy",
            "age": 0,
            "flip": False,
            "evidence_id": eid("XOM"),
        },
        {
            "ticker": "PFE",
            "direction": "LONG",
            "conviction": 0.6,
            "sector": "unknown",
            "age": 0,
            "flip": False,
            "evidence_id": eid("PFE"),
        },
    ]
    assert inputs["holds"] == [
        {
            "ticker": "AAPL",
            "side": "long",
            "weight": 0.03,
            "direction": "LONG",
            "conviction": 0.6,
            "sector": "Information Technology",
            "evidence_id": eid("AAPL"),
        },
        {
            "ticker": "BAC",
            "side": "short",
            "weight": 0.02,
            "direction": "SHORT",
            "conviction": 0.6,
            "sector": "unknown",
            "evidence_id": eid("BAC"),
        },
    ]
    assert (inputs["max_names"], inputs["slots"]) == (1, 0)


class _RecallRecorder:
    """A memory that records what it is asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def recall(
        self, agent: str, query: str, as_of: Any, k: Any, symbol: Any, *, kinds: Any
    ) -> list[Any]:
        self.calls.append((agent, query, k, symbol, frozenset(kinds)))
        return []


def test_the_pm_recalls_memory_k_lessons_and_episodes(pod_lake: Lake) -> None:
    memory = _RecallRecorder()
    ctx = _ctx(pod_lake, memory)  # type: ignore[arg-type]
    agent = pm_agent(FakeLLM())
    agent.prompt_inputs(agent.prepare(ctx))
    assert settings().memory_k == 3
    assert memory.calls == [(AGENT, MEMORY_QUERY, 3, None, frozenset({"lesson", "episode"}))]


def test_a_rationale_exactly_at_the_limit_is_no_problem(pod_lake: Lake) -> None:
    limit = settings().rationale_max_chars
    assert _problems(pod_lake, _good().model_copy(update={"rationale": "x" * limit})) == []
