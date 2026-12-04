"""Stage 35 Task 6: the three debaters with FakeLLM (plan D2, D4, D12): the prompt (evidence
items, transcript, questions, the red team's target, lessons recalled point in time), the turn
checks with their repair turn, the input checks, the speaker and the prompt versions."""

from collections.abc import Collection
from datetime import UTC, date, datetime

import pytest
from agent_helpers import report
from agent_world import World
from debate_world import BEAR, BULL, RED, claim, turn

from atlas.agents.context import AgentContext
from atlas.agents.debate import BearDebater, BullDebater, RedTeam
from atlas.agents.debate.debater import MEMORY_QUERY, PHASE_TEXT, REQUIRED_INPUTS, Debater
from atlas.agents.debate.evidence import debate_evidence
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.memory.retrieval import MEMORY_KINDS, Memory, MemoryKind
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError
from atlas.core.pit import AsOf
from atlas.core.types import DebatePhase, DebateRole, DebateTurn
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest

SYMBOL = "AAA"
CONFIG = AtlasConfig()
SUMMARY = "rpt:fundamental_analyst:summary"
SIGNAL = "rpt:fundamental_analyst:sig:news_0"
TRANSCRIPT = "Round 1, BEAR (opening):\n  BEAR1.1 [strength 0.6; cites x]: Margins fall."


def debater(cls: type[Debater], fake: FakeLLM, config: AtlasConfig = CONFIG) -> Debater:
    return cls(LLMGateway(fake, config), config=config, traces=TraceStore())


def evidence(world: World) -> tuple[object, ...]:
    reports = {"fundamental_analyst": report("news:1")}
    return debate_evidence(reports, world.view().as_of, symbol=SYMBOL)


def ctx(world: World, phase: DebatePhase = DebatePhase.REBUTTAL, **kw: object) -> AgentContext:
    inputs: dict[str, object] = {
        "symbol": SYMBOL,
        "phase": phase,
        "round": 1 if phase is DebatePhase.OPENING else 2,
        "evidence": evidence(world),
        "transcript": "(no turns yet)" if phase is DebatePhase.OPENING else TRANSCRIPT,
        "visible": () if phase is DebatePhase.OPENING else ("BEAR1.1",),
        "questions": (),
    }
    memory = kw.pop("memory", None)
    inputs.update(kw)
    return AgentContext(world.view(), memory=memory, inputs=inputs)  # type: ignore[arg-type]


def user_text(request: ProviderRequest) -> str:
    return request.messages[1].content


def system_text(request: ProviderRequest) -> str:
    return request.messages[0].content


def good_bull() -> DebateTurn:
    return turn(BULL, claim("[C:BEAR1.1] One quarter is not a trend.", SUMMARY, strength=0.7))


def test_the_three_debaters() -> None:
    expected = {
        BullDebater: ("bull_debater", BULL, "debate_bull.j2"),
        BearDebater: ("bear_debater", BEAR, "debate_bear.j2"),
        RedTeam: ("red_team", RED, "debate_red_team.j2"),
    }
    for cls, (name, role, template) in expected.items():
        assert (cls.name, cls.role, cls.prompt_template) == (name, role, template)
        assert cls.tier == "quick" and cls.tools == () and cls.output_schema is DebateTurn
        agent = debater(cls, FakeLLM())
        assert agent.prompt_version == f"{template}@v2|"
    assert REQUIRED_INPUTS == ("symbol", "phase", "round", "evidence", "transcript", "visible")
    assert set(PHASE_TEXT) == set(DebatePhase)


def test_the_bull_prompt(world: World) -> None:
    fake = FakeLLM({"bull_debater": good_bull()})
    out = debater(BullDebater, fake).run(
        ctx(world, questions=("Is the margin drop one-off?", "What about China?"))
    )
    assert not out.low_quality and out.output == good_bull()
    (request,) = fake.calls
    user, system = user_text(request), system_text(request)
    assert "Write the rebuttal of the BULL on AAA as of 2024-03-01 (round 2)." in user
    assert f"[E:{SUMMARY}]" in user and f"[E:{SIGNAL}]" in user
    assert "fundamental_analyst on AAA, confidence 0.8: AAA news is upbeat." in user
    assert "BEAR1.1 [strength 0.6; cites x]: Margins fall." in user
    assert "- Is the margin drop one-off?\n- What about China?" in user
    assert "(no memories)" in user
    assert "attack" not in user
    assert "You are the bull" in system
    assert "at most 5" in system  # agents.debate.max_claims
    assert "red team concedes nothing" not in system
    assert request.metadata["agent"] == "bull_debater" and request.tier == "quick"


def test_an_opening_shows_no_questions(world: World) -> None:
    fake = FakeLLM({"bear_debater": turn(BEAR, claim("Margins fall.", SUMMARY))})
    debater(BearDebater, fake).run(ctx(world, DebatePhase.OPENING))
    user = user_text(fake.calls[0])
    assert "Write the opening statement of the BEAR on AAA" in user
    assert "(no turns yet)" in user and "Questions put to you" not in user
    assert "You are the bear" in system_text(fake.calls[0])


@pytest.mark.parametrize(
    ("target", "text"),
    [
        (BULL, "attack the bull, who is ahead"),
        (BEAR, "attack the bear, who is ahead"),
        (None, "attack both sides (the debate is level)"),
    ],
)
def test_the_red_team_is_told_whom_to_attack(
    world: World, target: DebateRole | None, text: str
) -> None:
    label = "BULL1.1" if target is BULL else "BEAR1.1"
    fake = FakeLLM({"red_team": turn(RED, claim(f"[C:{label}] Priced in.", SUMMARY))})
    run = ctx(world, DebatePhase.CRITIQUE, target=target, visible=("BULL1.1", "BEAR1.1"))
    out = debater(RedTeam, fake).run(run)
    assert not out.low_quality
    assert f"Write the critique of the RED_TEAM on AAA as of 2024-03-01 (round 2): {text}." in (
        user_text(fake.calls[0])
    )
    assert "red team concedes nothing" in system_text(fake.calls[0])


def test_lessons_are_recalled_point_in_time_and_for_the_symbol(world: World) -> None:
    cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    known = "AAA bull debate: margin recoveries after one bad quarter held twice."
    later = "AAA bull debate: a lesson written after the as-of must not show."
    other = "A bear lesson that the bull must not see."
    memory.add_lesson("bull_debater", known, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    memory.add_lesson("bull_debater", later, created_at=datetime(2024, 3, 5, tzinfo=UTC))
    memory.add_lesson("bear_debater", other, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    fake = FakeLLM({"bull_debater": good_bull()})
    debater(BullDebater, fake, cfg).run(ctx(world, memory=memory))
    user = user_text(fake.calls[0])
    assert known in user and later not in user and other not in user
    assert MEMORY_QUERY.format(role="bull", symbol="AAA").startswith("bull debate on AAA")


def test_memory_k_zero_recalls_nothing(world: World) -> None:
    cfg = AtlasConfig.model_validate(
        {
            "agents": {
                "memory": {"embedder": "hash", "min_similarity": 0.0},
                "debate": {"memory_k": 0},
            }
        }
    )
    memory = AgentMemory(HashEmbedder(), config=cfg)
    memory.add_lesson("bull_debater", "AAA lesson", created_at=datetime(2024, 2, 1, tzinfo=UTC))
    fake = FakeLLM({"bull_debater": good_bull()})
    debater(BullDebater, fake, cfg).run(ctx(world, memory=memory))
    assert "AAA lesson" not in user_text(fake.calls[0])
    assert "(no memories)" in user_text(fake.calls[0])


def test_a_bad_turn_gets_one_repair_turn(world: World) -> None:
    own = turn(BULL, claim("[C:BULL1.1] As I said.", SUMMARY))
    fake = FakeLLM(
        {("bull_debater", "round-1"): own, ("bull_debater", "output_repair"): good_bull()}
    )
    out = debater(BullDebater, fake).run(ctx(world, visible=("BEAR1.1", "BULL1.1")))
    assert not out.low_quality and out.output == good_bull()
    assert len(fake.calls) == 2
    repair = fake.calls[1].messages[-1].content
    assert "[C:BULL1.1] is your own claim" in repair


def test_problems_left_after_the_repair_make_the_turn_low_quality(world: World) -> None:
    stubborn = turn(BULL, claim("[C:BEAR9.9] Wrong.", SUMMARY))
    fake = FakeLLM({"bull_debater": stubborn})
    out = debater(BullDebater, fake).run(ctx(world))
    assert out.low_quality
    assert out.problems == ("[C:BEAR9.9] names no claim shown in the transcript.",)
    assert out.trace.status == "low_quality"


def test_an_uncited_claim_is_a_citation_problem(world: World) -> None:
    uncited = turn(BULL, claim("Trust me, it is cheap."))
    fake = FakeLLM({"bull_debater": uncited})
    out = debater(BullDebater, fake).run(ctx(world))
    assert out.low_quality and out.citations.uncited_claims
    assert len(fake.calls) == 2  # one repair turn, then low quality


def test_the_speaker_is_the_debaters_role(world: World) -> None:
    wrong = good_bull().model_copy(update={"speaker": BEAR})
    fake = FakeLLM({"bull_debater": wrong})
    out = debater(BullDebater, fake).run(ctx(world))
    assert out.output.speaker is BULL
    assert out.low_quality  # the check asked for the right speaker and the model kept it wrong


def test_inputs_are_checked_before_any_call(world: World) -> None:
    fake = FakeLLM({"bull_debater": good_bull()})
    agent = debater(BullDebater, fake)
    full = ctx(world)
    for key in REQUIRED_INPUTS:
        inputs = {k: v for k, v in full.inputs.items() if k != key}
        with pytest.raises(ConfigError, match=key):
            agent.run(AgentContext(world.view(), inputs=inputs))
    with pytest.raises(ConfigError, match="DebatePhase"):
        agent.run(ctx(world, phase="REBUTTAL"))
    with pytest.raises(ConfigError, match="critique"):
        agent.run(ctx(world, DebatePhase.CRITIQUE))
    red = debater(RedTeam, FakeLLM({"red_team": good_bull()}))
    for phase in (DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.FINAL):
        with pytest.raises(ConfigError, match="cannot speak"):
            red.run(ctx(world, phase))
    assert fake.calls == []


def test_a_red_team_attack_on_the_side_behind_gets_a_repair_turn(world: World) -> None:
    off = turn(RED, claim("[C:BULL1.1] Crowded.", SUMMARY))
    on = turn(RED, claim("[C:BEAR1.1] Priced in.", SUMMARY))
    fake = FakeLLM({("red_team", "round-1"): off, ("red_team", "output_repair"): on})
    run = ctx(world, DebatePhase.CRITIQUE, target=BEAR, visible=("BULL1.1", "BEAR1.1"))
    out = debater(RedTeam, fake).run(run)
    assert not out.low_quality and out.output == on
    assert len(fake.calls) == 2
    assert "attack only the side that is ahead, the bear" in fake.calls[1].messages[-1].content


class _SpyMemory(AgentMemory):
    """An `AgentMemory` that records each `recall` call's arguments."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.calls: list[tuple[object, ...]] = []

    def recall(
        self,
        agent: str,
        query_text: str,
        as_of: AsOf | date,
        k: int | None = None,
        symbol: str | None = None,
        *,
        kinds: Collection[MemoryKind] = MEMORY_KINDS,
    ) -> list[Memory]:
        self.calls.append((agent, query_text, k, symbol, tuple(kinds)))
        return super().recall(agent, query_text, as_of, k, symbol, kinds=kinds)


@pytest.mark.parametrize(
    ("cls", "phase", "role"),
    [
        (BullDebater, DebatePhase.REBUTTAL, "bull"),
        (BearDebater, DebatePhase.REBUTTAL, "bear"),
        (RedTeam, DebatePhase.CRITIQUE, "red_team"),
    ],
)
def test_each_debater_recalls_memory_k_of_its_own_lessons_on_the_symbol(
    world: World, cls: type[Debater], phase: DebatePhase, role: str
) -> None:
    # Mutation (Task 13): the recall asks for the debater's own lessons (not its episodes),
    # `agents.debate.memory_k` of them, about this symbol, with the role's query.
    cfg = AtlasConfig.model_validate(
        {
            "agents": {
                "memory": {"embedder": "hash", "min_similarity": 0.0},
                "debate": {"memory_k": 2},
            }
        }
    )
    spy = _SpyMemory(HashEmbedder(), config=cfg)
    speaker = DebateRole(role.upper())
    fake = FakeLLM({cls.name: turn(speaker, claim("A point.", SUMMARY))})
    visible = ("BULL1.1", "BEAR1.1")
    debater(cls, fake, cfg).run(ctx(world, phase, memory=spy, visible=visible, target=None))
    expected = (cls.name, MEMORY_QUERY.format(role=role, symbol=SYMBOL), 2, SYMBOL, ("lesson",))
    assert spy.calls and set(spy.calls) == {expected}


def test_questions_are_optional(world: World) -> None:
    # Mutation (Task 13): a debater run without the "questions" input shows none.
    fake = FakeLLM({"bull_debater": good_bull()})
    full = ctx(world)
    inputs = {k: v for k, v in full.inputs.items() if k != "questions"}
    out = debater(BullDebater, fake).run(AgentContext(world.view(), inputs=inputs))
    assert not out.low_quality
    assert "Questions put to you" not in user_text(fake.calls[0])


def test_an_opening_that_concedes_is_told_it_sees_no_other_turn(world: World) -> None:
    # Mutation (Task 13): the turn check knows the phase: the repair turn of an opening that
    # concedes names the opening rule.
    bad = turn(BULL, claim("Cheap.", SUMMARY), concessions=["[C:BEAR1.1] Fair."])
    fake = FakeLLM(
        {("bull_debater", "round-1"): bad, ("bull_debater", "output_repair"): good_opening()}
    )
    out = debater(BullDebater, fake).run(ctx(world, DebatePhase.OPENING))
    assert not out.low_quality and len(fake.calls) == 2
    repair = fake.calls[1].messages[-1].content
    assert "An opening statement sees no other turn" in repair


def good_opening() -> DebateTurn:
    return turn(BULL, claim("Margins recover.", SUMMARY, strength=0.6))
