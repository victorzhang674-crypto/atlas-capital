"""Phase 4 checkpoint, Tier 2 item 1 (Codex audit A8): the Research Director is told which inputs
the debate discounted (they failed their checks after the repair turn) and sees the flag on their
evidence items; with every input passed its prompt does not change."""

from fundamental_world import FundamentalWorld
from test_director import (
    DAY,
    agent,
    debate,
    good_draft,
    run_ctx,
    user_text,
)

from atlas.agents.debate.evidence import LOW_QUALITY_NOTE
from atlas.agents.director import debate_text
from atlas.llm import FakeLLM


def flagged_debate():  # type: ignore[no-untyped-def]
    t = debate()
    return t.model_copy(
        update={
            "evidence": ("rpt:fundamental:summary", "rpt:technical:summary"),
            "discounted_inputs": ("fundamental",),
        }
    )


def test_the_debate_text_names_the_discounted_inputs() -> None:
    plain = debate_text(debate())
    text = debate_text(flagged_debate())
    head = text.splitlines()[0]
    assert "fundamental" in head and "low quality" in head and "discounted" in head
    assert text.splitlines()[0].startswith(plain.splitlines()[0])
    assert "discounted" not in plain.splitlines()[0]
    # the claim resting only on the flagged report is marked in the transcript lines
    assert "BULL1.1 [strength 0.5; cites rpt:fundamental:summary; discounted" in text


def test_the_director_sees_the_flag_on_the_evidence(fworld: FundamentalWorld) -> None:
    fake = FakeLLM({"research_director": good_draft(fworld)})
    agent(fake).run(run_ctx(fworld, debate=flagged_debate()))
    user = user_text(fake.calls[0])
    flagged_line = next(line for line in user.splitlines() if "fundamental on BBB" in line)
    assert LOW_QUALITY_NOTE in flagged_line
    other = next(line for line in user.splitlines() if "technical on BBB" in line)
    assert LOW_QUALITY_NOTE not in other


def test_with_nothing_discounted_the_prompt_does_not_change(fworld: FundamentalWorld) -> None:
    before = FakeLLM({"research_director": good_draft(fworld)})
    after = FakeLLM({"research_director": good_draft(fworld)})
    agent(before).run(run_ctx(fworld))
    same = debate().model_copy(update={"discounted_inputs": ()})
    agent(after).run(run_ctx(fworld, debate=same))
    assert before.calls[0].messages == after.calls[0].messages
    assert same.as_of == DAY
