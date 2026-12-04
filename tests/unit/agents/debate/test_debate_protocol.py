"""Stage 35 Task 7: the debate protocol with FakeLLM (plan D3-D5, D12): the rounds in order for
`max_rounds` 1, 2 (default) and 3, simultaneous rounds, early stop, the red team's target, the
questions each speaker gets, the citation discount end to end, the balance equal to the
scoring of the entries, fail safe and determinism."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from agent_helpers import report
from agent_world import World
from debate_world import BEAR, BULL, RED, claim, outlook, turn

from atlas.agents.debate import DebateProtocol, DebateResult
from atlas.agents.debate.render import NO_TURNS, prompt_transcript
from atlas.agents.debate.scoring import score_entries
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import DataError, LLMError
from atlas.core.types import DebatePhase, DebateTurn
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest

OP, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
SYMBOL = "AAA"
S = "rpt:fundamental_analyst:summary"
G = "rpt:fundamental_analyst:sig:news_0"
K = "rpt:fundamental_analyst:risk:1"
REPORTS = {"fundamental_analyst": report("news:1")}


def config(**debate: object) -> AtlasConfig:
    return AtlasConfig.model_validate(
        {"agents": {"debate": debate, "memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )


def script(
    bull: Sequence[DebateTurn], bear: Sequence[DebateTurn], red: Sequence[DebateTurn]
) -> FakeLLM:
    """Each debater answers its scripted turns in order (a repair turn takes the next one)."""
    return FakeLLM({"bull_debater": list(bull), "bear_debater": list(bear), "red_team": list(red)})


def protocol(fake: FakeLLM, cfg: AtlasConfig | None = None) -> DebateProtocol:
    cfg = cfg or config()
    return DebateProtocol(LLMGateway(fake, cfg), config=cfg, traces=TraceStore())


def run(world: World, fake: FakeLLM, cfg: AtlasConfig | None = None, **kw: object) -> DebateResult:
    return protocol(fake, cfg).run(world.view(), SYMBOL, REPORTS, **kw)  # type: ignore[arg-type]


def user(request: ProviderRequest) -> str:
    return request.messages[1].content


def questions_block(request: ProviderRequest) -> str:
    """The "Questions put to you" lines of a prompt ('' when there are none)."""
    text = user(request)
    if "Questions put to you:" not in text:
        return ""
    return text.split("Questions put to you:", 1)[1].split("Lessons from your memory", 1)[0]


def default_script() -> FakeLLM:
    """A full default debate. After the exchange: bull BULL1.1, BULL2.1 (BULL1.2 contested by
    BEAR2.1) = 2; bear BEAR2.1 (BEAR1.1 contested by BULL2.1) = 1 -> the red team attacks the
    bull. It contests BULL1.1; the bear's final concedes BULL2.1; the finals score no point
    (the bear's repeats BEAR2.1's text, still one point). Final: bull BULL2.1 = 1; bear
    BEAR2.1 = 1 -> balance 0."""
    return script(
        bull=[
            turn(BULL, claim("Cheap.", S, strength=0.7), claim("Momentum.", G)),
            turn(BULL, claim("[C:BEAR1.1] Coverage is enough.", S, strength=0.6)),
            turn(BULL, claim("[C:RED.1] Cheapness is cyclical.", S)),
        ],
        bear=[
            turn(BEAR, claim("Thin coverage.", K, strength=0.6)),
            turn(BEAR, claim("[C:BULL1.2] Momentum fades.", G), questions=["Why now?"]),
            turn(
                BEAR,
                claim("[C:RED.1] Momentum fades.", G),
                concessions=["[C:BULL2.1] Coverage is enough."],
            ),
        ],
        red=[
            turn(
                RED,
                claim("[C:BULL1.1] Cheap for a reason.", K, strength=0.8),
                questions=["What breaks the thesis?"],
            )
        ],
    )


def test_the_default_debate(world: World) -> None:
    fake = default_script()
    result = run(world, fake)
    t = result.transcript
    assert [(e.round, e.phase, e.turn.speaker) for e in t.entries] == [
        (1, OP, BULL),
        (1, OP, BEAR),
        (2, R, BULL),
        (2, R, BEAR),
        (3, C, RED),
        (3, F, BULL),
        (3, F, BEAR),
    ]
    assert [r.metadata["agent"] for r in fake.calls] == [
        "bull_debater",
        "bear_debater",
        "bull_debater",
        "bear_debater",
        "red_team",
        "bull_debater",
        "bear_debater",
    ]
    assert (t.ticker, t.as_of) == (SYMBOL, world.view().day)
    assert t.red_team_target is BULL and t.early_stop_round is None
    assert (t.bull_points, t.bear_points) == (1, 1)
    assert t.balance == 0.0
    rescored = score_entries(
        t.entries, config().agents.debate.uncited_weight, red_team_target=t.red_team_target
    )
    assert (rescored.bull_points, rescored.bear_points) == (t.bull_points, t.bear_points)
    assert t.evidence == (S, G, K)
    assert not any(e.low_quality for e in t.entries)
    assert len(result.outputs) == 7
    assert result.cost_usd == pytest.approx(sum(o.cost_usd for o in result.outputs))
    assert result.cost_usd > 0
    assert "attack the bull, who is ahead" in user(fake.calls[4])


def test_rounds_are_simultaneous(world: World) -> None:
    fake = default_script()
    run(world, fake)
    calls = fake.calls
    assert NO_TURNS in user(calls[0]) and NO_TURNS in user(calls[1])  # openings see nothing
    assert "Cheap." not in user(calls[1])
    assert "BEAR1.1" in user(calls[2]) and "BULL1.1" in user(calls[3])
    assert "Coverage is enough" not in user(calls[3])  # the bear's rebuttal: not BULL2.1
    assert "RED.1" in user(calls[5]) and "RED.1" in user(calls[6])
    assert "Cheapness is cyclical" not in user(calls[6])  # the bear's final: not BULL3.1


def test_each_speaker_gets_the_questions_put_to_it(world: World) -> None:
    fake = default_script()
    run(world, fake)
    calls = fake.calls
    assert questions_block(calls[2]) == ""  # nobody asked the bull anything in round 1
    assert "Why now?" not in questions_block(calls[4])  # the red team answers nothing
    bull_final, bear_final = questions_block(calls[5]), questions_block(calls[6])
    assert "Why now?" in bull_final and "What breaks the thesis?" in bull_final
    assert bear_final == ""  # the red team attacked the bull: its questions are the bull's


def test_a_level_debate_puts_the_red_teams_questions_to_both(world: World) -> None:
    fake = script(
        bull=[turn(BULL, claim("Cheap.", S))] * 2,
        bear=[turn(BEAR, claim("Thin.", K))] * 2,
        red=[turn(RED, claim("[C:BULL1.1] Both assume growth.", G), questions=["Base rate?"])],
    )
    t = run(world, fake, config(max_rounds=1)).transcript
    assert t.red_team_target is None
    assert "attack both sides (the debate is level)" in user(fake.calls[2])
    assert "Base rate?" in questions_block(fake.calls[3])
    assert "Base rate?" in questions_block(fake.calls[4])


@pytest.mark.parametrize(
    ("rounds", "shape"),
    [
        (1, [(1, OP), (1, OP), (2, C), (2, F), (2, F)]),
        (
            3,
            [(1, OP), (1, OP), (2, R), (2, R), (3, R), (3, R), (4, C), (4, F), (4, F)],
        ),
    ],
)
def test_max_rounds(world: World, rounds: int, shape: list[tuple[int, DebatePhase]]) -> None:
    exchanges = rounds
    fake = script(
        bull=[turn(BULL, claim("Cheap.", S))] * (1 + exchanges),
        bear=[turn(BEAR, claim("Thin.", K))] * (1 + exchanges),
        red=[turn(RED, claim("[C:BULL1.1] Priced in.", G))],
    )
    t = run(world, fake, config(max_rounds=rounds)).transcript
    assert [(e.round, e.phase) for e in t.entries] == shape
    assert t.early_stop_round is None


def converging(extra_rounds: int) -> FakeLLM:
    """Openings, then a rebuttal round where each side concedes the other's only claim, then
    `extra_rounds` scripted rebuttal turns that an early stop must leave unused."""
    return script(
        bull=[
            turn(BULL, claim("Cheap.", S, strength=0.7)),
            turn(BULL, claim("Cheap.", S, strength=0.7), concessions=["[C:BEAR1.1] Fair."]),
            *[turn(BULL, claim("unused bull", S))] * extra_rounds,
            turn(BULL, claim("[C:RED.1] Final.", S)),
        ],
        bear=[
            turn(BEAR, claim("Thin.", K, strength=0.6)),
            turn(BEAR, claim("Thin.", K, strength=0.6), concessions=["[C:BULL1.1] Fair."]),
            *[turn(BEAR, claim("unused bear", K))] * extra_rounds,
            turn(BEAR, claim("Thin.", K, strength=0.6)),
        ],
        red=[turn(RED, claim("[C:BULL1.1] Consensus is crowded.", G))],
    )


def test_early_stop_when_both_sides_concede_the_key_points(world: World) -> None:
    fake = converging(extra_rounds=0)  # round 3 must never be asked for
    t = run(world, fake, config(max_rounds=3)).transcript
    assert t.early_stop_round == 2
    assert [(e.round, e.phase) for e in t.entries] == [
        (1, OP),
        (1, OP),
        (2, R),
        (2, R),
        (3, C),
        (3, F),
        (3, F),
    ]
    assert "unused" not in " ".join(c.text for e in t.entries for c in e.turn.claims)
    # both openings conceded; level points, the bull stronger -> the red team attacks the bull's
    # "Cheap." (BULL1.1), which no concession lifts and which holds against its repeat BULL2.1
    # (audit A2, A5); the bear's "Thin." stands; the finals score no point: 0 v 1
    assert t.red_team_target is BULL
    assert (t.bull_points, t.bear_points) == (0, 1)


def test_converging_in_the_last_round_is_not_an_early_stop(world: World) -> None:
    t = run(world, converging(extra_rounds=0), config(max_rounds=2)).transcript
    assert t.early_stop_round is None and len(t.entries) == 7


def test_one_side_conceding_does_not_stop_the_debate(world: World) -> None:
    fake = script(
        bull=[
            turn(BULL, claim("Cheap.", S)),
            turn(BULL, claim("Cheap.", S), concessions=["[C:BEAR1.1] Fair."]),
            turn(BULL, claim("Still cheap.", S)),
            turn(BULL, claim("Cheap.", S)),
        ],
        bear=[
            turn(BEAR, claim("Thin.", K)),
            turn(BEAR, claim("More.", K)),
            turn(BEAR, claim("Thin.", K)),
            turn(BEAR, claim("Thin.", K)),
        ],
        red=[turn(RED, claim("[C:BEAR2.1] Weak.", G))],
    )
    t = run(world, fake, config(max_rounds=3)).transcript
    assert t.early_stop_round is None and len(t.entries) == 9


def test_early_stop_weighs_the_key_points_as_configured(world: World) -> None:
    # Mutation (Task 13): the protocol hands `key_points` (2) and `uncited_weight` to the
    # early-stop check. Each opening has an uncited claim stronger than its third, cited one;
    # discounted (0.9 x 0.25 < 0.3), it is not a key point, so conceding the other two stops
    # the debate. Every claim a key point, or no discount, would let round 3 run.
    bull_open = turn(
        BULL,
        claim("Cheap.", S, strength=0.7),
        claim("Hype.", strength=0.9),
        claim("Buybacks.", G, strength=0.3),
    )
    bear_open = turn(
        BEAR,
        claim("Thin.", K, strength=0.6),
        claim("Doom.", strength=0.9),
        claim("Margins.", K, strength=0.3),
    )
    fake = script(
        # each uncited opening is answered again in its repair turn
        bull=[
            bull_open,
            bull_open,
            turn(BULL, claim("Cheap.", S, strength=0.7), concessions=["[C:BEAR1.1] [C:BEAR1.3]"]),
            turn(BULL, claim("[C:RED.1] Final.", S)),
        ],
        bear=[
            bear_open,
            bear_open,
            turn(BEAR, claim("Thin.", K, strength=0.6), concessions=["[C:BULL1.1] [C:BULL1.3]"]),
            turn(BEAR, claim("[C:RED.1] Final.", K)),
        ],
        red=[turn(RED, claim("Both sides ignore the base rate.", S))],
    )
    from structlog.testing import capture_logs

    with capture_logs() as logs:
        t = run(world, fake, config(max_rounds=3)).transcript
    assert t.early_stop_round == 2 and len(t.entries) == 7
    assert t.entries[0].low_quality and t.entries[1].low_quality
    (done,) = [e for e in logs if e["event"] == "debate.done"]
    assert (done["early_stop_round"], done["low_quality"]) == (2, 2)
    assert not t.entries[0].turn.claims[1].evidence_ids


def test_a_red_team_attack_on_the_side_behind_is_ignored_in_the_score(world: World) -> None:
    # Audit A3 end to end (mutation, Task 13): the red team attacks the bull (level points,
    # the bull stronger) but contests the bear's claim in its turn and in its repair turn. The
    # turn stays (low quality); the final score ignores that contest, so the bear keeps its
    # point: 1 v 1, balance 0 (counting it would give 1 v 0).
    fake = script(
        bull=[turn(BULL, claim("Cheap.", S, strength=0.7)), turn(BULL, claim("[C:RED.1] No.", S))],
        bear=[turn(BEAR, claim("Thin.", K, strength=0.6)), turn(BEAR, claim("[C:RED.1] No.", K))],
        red=[turn(RED, claim("[C:BEAR1.1] Coverage is fine.", G))] * 2,
    )
    t = run(world, fake, config(max_rounds=1)).transcript
    assert t.red_team_target is BULL
    assert t.entries[2].phase is C and t.entries[2].low_quality
    assert (t.bull_points, t.bear_points, t.balance) == (1, 1, 0.0)


def test_the_protocol_hands_its_services_to_every_debater_and_logs_the_result(
    world: World, tmp_path: Path
) -> None:
    # Mutation (Task 13): the config, prompts, audit log and clock given to the protocol reach
    # all three debaters, and the finished debate is logged.
    import json
    from datetime import UTC, datetime

    from agent_helpers import StepClock
    from structlog.testing import capture_logs

    from atlas.agents.prompting import PROMPTS_DIR, PromptRegistry
    from atlas.core.audit import AuditLog
    from atlas.core.run_context import run_context

    folder = tmp_path / "prompts"
    folder.mkdir()
    for name in ("debate_bull", "debate_bear", "debate_red_team"):
        text = (PROMPTS_DIR / f"{name}.j2").read_text()
        (folder / f"{name}.j2").write_text(text.replace("{# version: 2 #}", "{# version: 9 #}", 1))
    cfg = config(max_claims=4)
    fake = default_script()
    path = tmp_path / "audit.jsonl"
    start = datetime(2030, 1, 1, tzinfo=UTC)
    with run_context(as_of=world.view().day) as active, capture_logs() as logs:
        p = DebateProtocol(
            LLMGateway(fake, cfg),
            config=cfg,
            prompts=PromptRegistry([folder]),
            traces=TraceStore(),
            audit=AuditLog(path),
            clock=StepClock(start),
        )
        result = p.run(world.view(), SYMBOL, REPORTS)
    # config: every turn is told the configured claim limit
    assert len(fake.calls) == 7
    assert all("at most 4," in " ".join(m.content for m in c.messages) for c in fake.calls)
    # prompts: the given registry's templates
    assert [d.prompt_version.split("|")[0] for d in (p.bull, p.bear, p.red_team)] == [
        "debate_bull.j2@v9",
        "debate_bear.j2@v9",
        "debate_red_team.j2@v9",
    ]
    # audit: one AGENT_REPORT per turn, in the run
    events = [json.loads(line) for line in path.read_text().splitlines()]
    assert [e["actor"] for e in events] == [
        "bull_debater",
        "bear_debater",
        "bull_debater",
        "bear_debater",
        "red_team",
        "bull_debater",
        "bear_debater",
    ]
    assert {e["run_id"] for e in events} == {active.run_id}
    # clock: the trace times are the given clock's
    assert all(start <= o.trace.started_at < start.replace(minute=5) for o in result.outputs)
    # the log line of the finished debate
    (done,) = [e for e in logs if e["event"] == "debate.done"]
    t = result.transcript
    assert {k: done[k] for k in ("symbol", "as_of", "turns", "balance")} == {
        "symbol": SYMBOL,
        "as_of": world.view().day.isoformat(),
        "turns": 7,
        "balance": t.balance,
    }
    assert (done["red_team_target"], done["early_stop_round"], done["low_quality"]) == (
        t.red_team_target.value if t.red_team_target else None,
        None,
        0,
    )


def test_a_turn_over_the_claim_limit_keeps_its_strongest_claims(world: World) -> None:
    # Mutation (Task 13): the protocol caps every turn at `max_claims`, also one whose repair
    # turn is still over the limit (it stays, low quality).
    over = turn(BULL, claim("Cheap.", S, strength=0.4), claim("Momentum.", G, strength=0.8))
    fake = script(
        bull=[over, over, turn(BULL, claim("[C:RED.1] No.", S))],
        bear=[turn(BEAR, claim("Thin.", K)), turn(BEAR, claim("[C:RED.1] No.", K))],
        red=[turn(RED, claim("Both sides ignore the base rate.", S))],
    )
    t = run(world, fake, config(max_rounds=1, max_claims=1, key_points=1)).transcript
    opening = t.entries[0]
    assert opening.low_quality and [c.text for c in opening.turn.claims] == ["Momentum."]


def citation_script(cited: bool) -> FakeLLM:
    """A one-round debate whose only difference is whether the bull's opening cites. The red
    team contests no claim (it attacks the bull in one world and the bear in the other); the
    finals answer it and score no point."""
    final = turn(BULL, claim("[C:RED.1] Red is wrong.", S))
    opening = (
        turn(BULL, claim("Cheap.", S), claim("Momentum.", G))
        if cited
        else turn(BULL, claim("Cheap."), claim("Momentum.", "made:up"))
    )
    return script(
        # the uncited opening is answered again in its repair turn (and stays uncited)
        bull=[opening, final] if cited else [opening, opening, final],
        bear=[turn(BEAR, claim("Thin coverage.", K)), turn(BEAR, claim("[C:RED.1] No.", K))],
        red=[turn(RED, claim("Both sides ignore the base rate.", S))],
    )


def test_uncited_claims_are_measurably_discounted(world: World) -> None:
    """Brief acceptance: "uncited claims are measurably discounted"."""
    w = config().agents.debate.uncited_weight
    cited = run(world, citation_script(True), config(max_rounds=1)).transcript
    uncited = run(world, citation_script(False), config(max_rounds=1)).transcript
    # cited: bull Cheap., Momentum. = 2; bear Thin coverage. = 1 -> 1/3. Uncited: the bull's
    # opening scores nothing: 0 v 1 -> -1.
    assert (cited.bull_points, cited.bear_points) == (2, 1)
    assert cited.balance == pytest.approx(1 / 3)
    assert (uncited.bull_points, uncited.bear_points, uncited.balance) == (0, 1, -1.0)
    assert (cited.red_team_target, uncited.red_team_target) == (BULL, BEAR)
    opening = uncited.entries[0]
    assert opening.low_quality and opening.dropped_ids == ("made:up",)
    assert all(not c.evidence_ids for c in opening.turn.claims)
    assert score_entries(uncited.entries[:2], w, red_team_target=None).strength(
        BULL
    ) == pytest.approx(2 * 0.5 * w)
    assert score_entries(cited.entries[:2], w, red_team_target=None).strength(
        BULL
    ) == pytest.approx(1.0)
    assert (cited.red_team_target, uncited.red_team_target) == (BULL, BEAR)


def test_a_failing_debater_fails_the_debate(world: World) -> None:
    fake = default_script()
    fake.add("red_team", None, LLMError("provider down"))
    with pytest.raises(LLMError, match="provider down"):
        run(world, fake)


def test_reports_of_another_day_are_refused_before_any_call(world: World) -> None:
    fake = default_script()
    with pytest.raises(DataError):
        protocol(fake).run(world.view(), "BBB", REPORTS)
    assert fake.calls == []


def test_the_macro_outlook_and_the_sector_tilt_reach_the_evidence(world: World) -> None:
    fake = default_script()
    view = world.view()
    t = run(world, fake, outlook=outlook(view.day, tilts={"Tech": 0.3})).transcript
    assert t.evidence[:3] == (S, G, K) and "rpt:macro:outlook" in t.evidence
    assert "tilt of sector Tech 0.3" in user(fake.calls[0])


def test_lessons_reach_the_debaters(world: World) -> None:
    from datetime import UTC, datetime

    cfg = config()
    memory = AgentMemory(HashEmbedder(), config=cfg)
    lesson = "AAA red team: crowded longs unwound fast last time."
    memory.add_lesson("red_team", lesson, created_at=datetime(2024, 2, 1, tzinfo=UTC))
    fake = default_script()
    run(world, fake, cfg, memory=memory)
    assert lesson in user(fake.calls[4])
    assert lesson not in user(fake.calls[0])


def test_the_debate_is_deterministic(world: World) -> None:
    first = run(world, default_script()).transcript
    second = run(world, default_script()).transcript
    assert first == second
    assert first.model_dump_json() == second.model_dump_json()


def test_prompt_transcript() -> None:
    from debate_world import default_entries

    assert prompt_transcript(()) == NO_TURNS
    text = prompt_transcript(default_entries()[:2])
    assert text == (
        "Round 1, BULL (opening):\n"
        "  BULL1.1 [strength 0.5; cites rpt:x:summary]: bull a\n"
        "Round 1, BEAR (opening):\n"
        "  BEAR1.1 [strength 0.5; cites rpt:y:summary]: bear a"
    )
    full = prompt_transcript(
        [
            *default_entries()[:4],
            default_entries()[4].model_copy(
                update={
                    "turn": turn(RED, claim("[C:BULL1.1] x"), concessions=["c"], questions=["q?"])
                }
            ),
        ]
    )
    assert full.endswith(
        "Round 3, RED_TEAM (critique):\n"
        "  RED.1 [strength 0.5; cites nothing]: [C:BULL1.1] x\n"
        "  Concedes: c\n"
        "  Asks: q?"
    )


def test_a_finished_debate_is_stored_and_a_failed_one_is_not(world: World) -> None:
    from atlas.agents.debate.store import DebateStore
    from atlas.core.run_context import run_context

    store = DebateStore()
    cfg = config()
    with run_context(stage="35") as run:
        result = DebateProtocol(
            LLMGateway(default_script(), cfg), config=cfg, traces=TraceStore(), store=store
        ).run(world.view(), SYMBOL, REPORTS)
    (stored,) = store.debates()
    assert stored.transcript == result.transcript and stored.run_id == run.run_id
    failing = default_script()
    failing.add("bear_debater", None, LLMError("down"))
    with pytest.raises(LLMError):
        DebateProtocol(LLMGateway(failing, cfg), config=cfg, traces=TraceStore(), store=store).run(
            world.view(), SYMBOL, REPORTS
        )
    assert len(store.debates()) == 1
