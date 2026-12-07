"""Phase 4 checkpoint, Tier 2 item 1 (Codex audit A8, transport half): an analyst report or macro
outlook that still fails its checks after the repair turn is visible to the debate and
discounted in its balance; with every input passed nothing changes, prompts included."""

from collections.abc import Sequence

import pytest
from agent_helpers import report
from agent_world import World
from debate_world import BEAR, BULL, RED, claim, entry, outlook, transcript, turn

from atlas.agents.debate import DebateProtocol
from atlas.agents.debate.evidence import LOW_QUALITY_NOTE, debate_evidence, discounted_ids
from atlas.agents.debate.render import prompt_transcript, render_transcript
from atlas.agents.debate.scoring import (
    converged,
    effective_strength,
    is_cited,
    key_points,
    score_entries,
    transcript_discounted_ids,
)
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import DataError
from atlas.core.types import DebatePhase, DebateTranscript, DebateTurn
from atlas.llm import FakeLLM, LLMGateway

OP, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
W = 0.25
SYMBOL = "AAA"
WEAK_S = "rpt:fundamental_analyst:summary"
WEAK_G = "rpt:fundamental_analyst:sig:news_0"
GOOD_S = "rpt:technical_analyst:summary"
GOOD_K = "rpt:technical_analyst:risk:1"
REPORTS = {"fundamental_analyst": report("news:1"), "technical_analyst": report("news:2")}
FLAGGED = frozenset({"fundamental_analyst"})


# --- evidence ---------------------------------------------------------------------------------


def test_a_flagged_report_says_so_in_its_summary_item_only(world: World) -> None:
    as_of = world.view().as_of
    plain = debate_evidence(REPORTS, as_of, symbol=SYMBOL)
    flagged = debate_evidence(REPORTS, as_of, symbol=SYMBOL, low_quality=FLAGGED)
    assert [e.id for e in plain] == [e.id for e in flagged]
    changed = [b for a, b in zip(plain, flagged, strict=True) if a != b]
    assert [e.id for e in changed] == [WEAK_S]
    assert changed[0].text == plain[0].text + " " + LOW_QUALITY_NOTE
    assert "low quality" in LOW_QUALITY_NOTE.casefold() and "discounted" in LOW_QUALITY_NOTE


def test_no_flag_gives_the_same_items_as_before(world: World) -> None:
    as_of = world.view().as_of
    assert debate_evidence(
        REPORTS, as_of, symbol=SYMBOL, low_quality=frozenset()
    ) == debate_evidence(REPORTS, as_of, symbol=SYMBOL)


def test_a_flagged_macro_outlook_says_so_in_its_outlook_item(world: World) -> None:
    as_of = world.view().as_of
    day_outlook = outlook(as_of.day)
    plain = debate_evidence(REPORTS, as_of, symbol=SYMBOL, outlook=day_outlook)
    flagged = debate_evidence(
        REPORTS, as_of, symbol=SYMBOL, outlook=day_outlook, low_quality=frozenset({"macro"})
    )
    changed = [b.id for a, b in zip(plain, flagged, strict=True) if a != b]
    assert changed == ["rpt:macro:outlook"]


@pytest.mark.parametrize("names", [{"quant_analyst"}, {"macro"}])
def test_a_flag_for_an_input_not_given_raises(world: World, names: set[str]) -> None:
    with pytest.raises(DataError, match="low quality"):
        debate_evidence(REPORTS, world.view().as_of, symbol=SYMBOL, low_quality=frozenset(names))


def test_discounted_ids_are_the_items_of_the_flagged_inputs() -> None:
    ids = (WEAK_S, WEAK_G, GOOD_S, "rpt:macro:outlook", "rpt:macro:view:1", "rpt:fundamental_x:s")
    assert discounted_ids(ids, FLAGGED) == frozenset({WEAK_S, WEAK_G})
    assert discounted_ids(ids, frozenset({"macro"})) == frozenset(
        {"rpt:macro:outlook", "rpt:macro:view:1"}
    )
    assert discounted_ids(ids, frozenset()) == frozenset()


# --- scoring ----------------------------------------------------------------------------------


def test_a_claim_resting_only_on_flagged_items_counts_as_uncited() -> None:
    weak = frozenset({WEAK_S, WEAK_G})
    only_weak = claim("Cheap.", WEAK_S, WEAK_G, strength=0.8)
    mixed = claim("Cheap.", WEAK_S, GOOD_S, strength=0.8)
    assert is_cited(only_weak) and not is_cited(only_weak, weak)
    assert is_cited(mixed, weak)
    assert effective_strength(only_weak, W, weak) == pytest.approx(0.8 * W)
    assert effective_strength(mixed, W, weak) == pytest.approx(0.8)


def _exchange() -> tuple:
    """Bull opens on the flagged report only (BULL1.1) and on a passed one (BULL1.2); the bear
    opens on a passed report (BEAR1.1); in round 2 the bear contests BULL1.2 citing only the
    flagged report, and the bull contests BEAR1.1 citing a passed one."""
    return (
        entry(1, OP, turn(BULL, claim("Cheap.", WEAK_S), claim("Trend up.", GOOD_S))),
        entry(1, OP, turn(BEAR, claim("Thin coverage.", GOOD_K))),
        entry(2, R, turn(BULL, claim("[C:BEAR1.1] Coverage is fine.", GOOD_S))),
        entry(2, R, turn(BEAR, claim("[C:BULL1.2] Trend fades.", WEAK_G))),
    )


def test_flagged_items_neither_score_nor_contest() -> None:
    entries = _exchange()
    plain = score_entries(entries, W, red_team_target=None)
    weak = score_entries(entries, W, red_team_target=None, weak_ids=frozenset({WEAK_S, WEAK_G}))
    # without the flag: BULL1.1 and BULL2.1 count, BULL1.2 is contested; BEAR2.1 counts
    assert (plain.bull_points, plain.bear_points) == (2, 1)
    # with it: BULL1.1 rests on the flagged report only (no point); BEAR2.1 is no point and
    # contests nothing, so BULL1.2 now stands
    assert (weak.bull_points, weak.bear_points) == (2, 0)
    by_label = {c.label: c for c in weak.claims}
    assert not by_label["BULL1.1"].cited and not by_label["BULL1.1"].counts
    assert by_label["BULL1.2"].contested_by == () and by_label["BULL1.2"].counts
    assert not by_label["BEAR2.1"].cited


def test_key_points_and_convergence_use_the_discount() -> None:
    weak = frozenset({WEAK_S})
    first = entry(1, OP, turn(BULL, claim("a", WEAK_S, strength=0.9), claim("b", GOOD_S)))
    assert key_points(first, 1, W) == ("BULL1.1",)
    assert key_points(first, 1, W, weak) == ("BULL1.2",)
    bear = entry(1, OP, turn(BEAR, claim("c", GOOD_K)))
    bull_now = entry(2, R, turn(BULL, claim("d", GOOD_S), concessions=["[C:BEAR1.1] c"]))
    bear_now = entry(2, R, turn(BEAR, claim("e", GOOD_K), concessions=["[C:BULL1.2] b"]))
    assert not converged((first, bear), (bull_now, bear_now), 1, W)
    assert converged((first, bear), (bull_now, bear_now), 1, W, weak)


def test_transcript_discounted_ids_come_from_its_evidence_and_inputs() -> None:
    t = transcript(evidence=(WEAK_S, WEAK_G, GOOD_S), discounted_inputs=("fundamental_analyst",))
    assert transcript_discounted_ids(t) == frozenset({WEAK_S, WEAK_G})
    assert transcript_discounted_ids(transcript(evidence=(WEAK_S,))) == frozenset()


# --- the transcript ---------------------------------------------------------------------------


def test_a_transcript_records_its_discounted_inputs_and_round_trips() -> None:
    assert transcript().discounted_inputs == ()
    t = transcript(evidence=(WEAK_S,), discounted_inputs=("fundamental_analyst", "macro"))
    assert DebateTranscript.model_validate_json(t.model_dump_json()) == t
    old = transcript().model_dump(mode="json")
    del old["discounted_inputs"]  # a transcript stored before the field existed
    assert DebateTranscript.model_validate(old) == transcript()


def test_the_rendering_names_the_discounted_inputs_and_claims() -> None:
    entries = _exchange()
    t = transcript(
        entries,
        bull=2,
        bear=0,
        evidence=(WEAK_S, WEAK_G, GOOD_S, GOOD_K),
        discounted_inputs=("fundamental_analyst",),
    )
    text = render_transcript(t)
    assert "fundamental_analyst" in text.split("### ", 1)[0]  # named in the score lines
    assert "**BULL1.1** (strength 0.50; cites only low-quality inputs, discounted)" in text
    assert "**BULL1.2** (strength 0.50; cites `rpt:technical_analyst:summary`)" in text
    clean = transcript(entries, bull=2, bear=1, evidence=(WEAK_S, WEAK_G, GOOD_S, GOOD_K))
    assert "low-quality" not in render_transcript(clean)


def test_the_prompt_transcript_marks_discounted_claims_only_when_asked() -> None:
    entries = _exchange()
    assert prompt_transcript(entries, frozenset()) == prompt_transcript(entries)
    marked = prompt_transcript(entries, frozenset({WEAK_S, WEAK_G}))
    lines = [line for line in marked.splitlines() if "discounted" in line]
    assert [line.split()[0] for line in lines] == ["BULL1.1", "BEAR2.1"]


# --- the protocol -----------------------------------------------------------------------------


def config() -> AtlasConfig:
    return AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )


def script(
    bull: Sequence[DebateTurn], bear: Sequence[DebateTurn], red: Sequence[DebateTurn]
) -> FakeLLM:
    return FakeLLM({"bull_debater": list(bull), "bear_debater": list(bear), "red_team": list(red)})


def flagged_script() -> FakeLLM:
    """Bull: one claim on the flagged report only, one on a passed one; bear: one on a passed
    one, contesting BULL1.2 with the flagged report in round 2."""
    return script(
        bull=[
            turn(BULL, claim("Cheap.", WEAK_S), claim("Trend up.", GOOD_S)),
            turn(BULL, claim("Still cheap.", WEAK_S)),
            turn(BULL, claim("Final.", GOOD_S)),
        ],
        bear=[
            turn(BEAR, claim("Thin coverage.", GOOD_K)),
            turn(BEAR, claim("[C:BULL1.2] Trend fades.", WEAK_G)),
            turn(BEAR, claim("Final.", GOOD_K)),
        ],
        red=[turn(RED, claim("[C:BULL1.1] Priced in.", GOOD_K))],
    )


def run(world: World, fake: FakeLLM, **kw: object) -> DebateTranscript:
    cfg = config()
    protocol = DebateProtocol(LLMGateway(fake, cfg), config=cfg, traces=TraceStore())
    return protocol.run(world.view(), SYMBOL, REPORTS, **kw).transcript  # type: ignore[arg-type]


def test_the_debate_discounts_a_flagged_report(world: World) -> None:
    plain = run(world, flagged_script())
    fake = flagged_script()
    flagged = run(world, fake, low_quality=FLAGGED)
    assert plain.discounted_inputs == ()
    assert flagged.discounted_inputs == ("fundamental_analyst",)
    # plain: the red team attacks the bull (2-2, more strength) and contests BULL1.1; BEAR2.1
    # contests BULL1.2: bull BULL2.1 = 1, bear BEAR1.1 and BEAR2.1 = 2
    assert (plain.bull_points, plain.bear_points, plain.red_team_target) == (1, 2, BULL)
    # flagged: BULL1.1, BULL2.1 and BEAR2.1 rest on the flagged report only (no point, and
    # BEAR2.1 contests nothing): bull BULL1.2 = 1, bear BEAR1.1 = 1
    assert (flagged.bull_points, flagged.bear_points, flagged.balance) == (1, 1, 0.0)
    assert flagged.red_team_target is BULL
    rescored = score_entries(
        flagged.entries,
        config().agents.debate.uncited_weight,
        red_team_target=flagged.red_team_target,
        weak_ids=transcript_discounted_ids(flagged),
    )
    assert (rescored.bull_points, rescored.bear_points) == (
        flagged.bull_points,
        flagged.bear_points,
    )
    opening = fake.calls[0].messages[1].content
    assert LOW_QUALITY_NOTE in opening


def test_with_every_input_passed_the_prompts_do_not_change(world: World) -> None:
    before, after = flagged_script(), flagged_script()
    a = run(world, before)
    b = run(world, after, low_quality=frozenset())
    assert a == b
    assert [r.messages for r in before.calls] == [r.messages for r in after.calls]
