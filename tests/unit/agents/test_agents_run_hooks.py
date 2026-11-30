"""Stage 33: three `BaseAgent` hooks the macro economist needs, each with a default that leaves
every earlier agent unchanged (so their recordings replay):

- `prepare(ctx)`: the context the run uses, made once at its start inside the traced part (the
  economist computes the day's regime there, once per run); default: `ctx` itself;
- `cap_low_quality(ctx, output, cap)`: how a `low_quality` output is capped; default: Stage 26's
  `cap_confidence` (a `MacroOutlook` has no confidence, so the economist caps its convictions
  and its risk appetite instead);
- `finalize_with_evidence(ctx, output, evidence)`: `finalize` with the evidence the run showed
  the model; default: `finalize(ctx, output)` (the economist keeps only shown ids in its
  `evidence` list).
"""

import dataclasses

import pytest
from agent_helpers import EchoAnalyst, StepClock, report
from agent_world import AGENT_PROMPTS, World

from atlas.agents.context import AgentContext
from atlas.agents.evidence import EvidenceLedger, cap_confidence
from atlas.agents.prompting import PromptRegistry
from atlas.core.config import AtlasConfig
from atlas.core.types.research import AnalystReport
from atlas.llm import FakeLLM, LLMGateway


def build[A: EchoAnalyst](cls: type[A], fake: FakeLLM) -> A:
    cfg = AtlasConfig()
    return cls(
        LLMGateway(fake, cfg),
        config=cfg,
        prompts=PromptRegistry([AGENT_PROMPTS]),
        clock=StepClock(),
    )


# --- prepare -----------------------------------------------------------------------------------


class Preparing(EchoAnalyst):
    """Adds `symbol` to the inputs in `prepare` and records the contexts the hooks see."""

    name = "preparing_analyst"
    seen: list[AgentContext]

    def prepare(self, ctx: AgentContext) -> AgentContext:
        self.seen = [ctx]
        return dataclasses.replace(ctx, inputs={**ctx.inputs, "symbol": "AAA"})

    def gather(self, ctx: AgentContext):  # type: ignore[no-untyped-def]
        self.seen.append(ctx)
        return super().gather(ctx)

    def finalize(self, ctx: AgentContext, output: AnalystReport) -> AnalystReport:
        self.seen.append(ctx)
        return output


def test_prepare_makes_the_context_every_later_hook_sees(world: World, fake_llm: FakeLLM) -> None:
    fake_llm.add("preparing_analyst", None, report("news:alpaca-2"))
    agent = build(Preparing, fake_llm)
    given = world.ctx()
    out = agent.run(given)
    first, *later = agent.seen
    assert first is given
    assert later and all(c.inputs["symbol"] == "AAA" for c in later)
    assert all(c is later[0] for c in later)  # made once per run
    assert out.trace.status == "ok"


def test_a_failing_prepare_fails_the_run_and_is_traced(world: World, fake_llm: FakeLLM) -> None:
    class Broken(EchoAnalyst):
        name = "broken_prepare"

        def prepare(self, ctx: AgentContext) -> AgentContext:
            raise RuntimeError("no regime")

    agent = build(Broken, fake_llm)
    with pytest.raises(RuntimeError, match="no regime"):
        agent.run(world.ctx(inputs={"symbol": "AAA"}))
    (trace,) = agent.traces.traces("broken_prepare")
    assert trace.status == "failed" and "no regime" in (trace.error or "")
    assert fake_llm.calls == []  # nothing spent


def test_the_default_prepare_is_the_identity(world: World, fake_llm: FakeLLM) -> None:
    agent = build(EchoAnalyst, fake_llm)
    ctx = world.ctx(inputs={"symbol": "AAA"})
    assert agent.prepare(ctx) is ctx


# --- cap_low_quality ---------------------------------------------------------------------------


class Halving(EchoAnalyst):
    """Caps a low-quality report's confidence at half the configured cap, recording the cap."""

    name = "halving_analyst"
    caps: list[float]

    def cap_low_quality(
        self, ctx: AgentContext, output: AnalystReport, cap: float
    ) -> AnalystReport:
        self.caps.append(cap)
        return output.model_copy(update={"confidence": min(output.confidence, cap / 2)})


def test_cap_low_quality_replaces_the_default_cap(world: World, fake_llm: FakeLLM) -> None:
    bad = report("news:alpaca-9", confidence=0.9)  # an unknown id: low quality after the repair
    fake_llm.add("halving_analyst", None, bad, bad)
    agent = build(Halving, fake_llm)
    agent.caps = []
    out = agent.run(world.ctx(inputs={"symbol": "AAA"}))
    assert out.low_quality
    assert agent.caps == [pytest.approx(0.3)]  # agents.low_quality_confidence_cap
    assert out.output.confidence == pytest.approx(0.15)


def test_cap_low_quality_is_not_called_for_a_good_run(world: World, fake_llm: FakeLLM) -> None:
    fake_llm.add("halving_analyst", None, report("news:alpaca-2", confidence=0.9))
    agent = build(Halving, fake_llm)
    agent.caps = []
    out = agent.run(world.ctx(inputs={"symbol": "AAA"}))
    assert not out.low_quality and agent.caps == []
    assert out.output.confidence == pytest.approx(0.9)


def test_the_default_cap_is_cap_confidence(world: World, fake_llm: FakeLLM) -> None:
    agent = build(EchoAnalyst, fake_llm)
    ctx = world.ctx(inputs={"symbol": "AAA"})
    high = report("news:alpaca-2", confidence=0.9)
    assert agent.cap_low_quality(ctx, high, 0.3) == cap_confidence(high, 0.3)


# --- finalize_with_evidence --------------------------------------------------------------------


class Listing(EchoAnalyst):
    """Writes the ids the run showed into the risks."""

    name = "listing_analyst"

    def finalize_with_evidence(
        self, ctx: AgentContext, output: AnalystReport, evidence: EvidenceLedger
    ) -> AnalystReport:
        return output.model_copy(update={"risks": evidence.ids})


def test_finalize_with_evidence_sees_the_shown_evidence(world: World, fake_llm: FakeLLM) -> None:
    fake_llm.add("listing_analyst", None, report("news:alpaca-2"))
    out = build(Listing, fake_llm).run(world.ctx(inputs={"symbol": "AAA"}))
    assert out.output.risks == out.trace.evidence_ids
    assert "news:alpaca-2" in out.output.risks


def test_the_default_finalize_with_evidence_calls_finalize(world: World, fake_llm: FakeLLM) -> None:
    class Marking(EchoAnalyst):
        name = "marking_analyst"

        def finalize(self, ctx: AgentContext, output: AnalystReport) -> AnalystReport:
            return output.model_copy(update={"summary": "finalized"})

    fake_llm.add("marking_analyst", None, report("news:alpaca-2"))
    out = build(Marking, fake_llm).run(world.ctx(inputs={"symbol": "AAA"}))
    assert out.output.summary == "finalized"
