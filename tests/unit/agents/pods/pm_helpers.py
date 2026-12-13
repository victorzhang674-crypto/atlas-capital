"""Helpers for the Stage 38 PM and pod tests: the PM agent and the pod on a FakeLLM, decisions
built from registry records, and the prompt texts of a recorded request."""

from typing import Any

from pod_world import DAY

from atlas.agents.pods.base import PodBook
from atlas.agents.pods.fundamental_ls import (
    FundamentalLSPod,
    FundamentalPM,
    PMAction,
    PMDecision,
    PMDraft,
    thesis_evidence_id,
)
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodPMConfig
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest

CONFIG = AtlasConfig()
POD = "fundamental_ls"
AGENT = "fundamental_ls_pm"


def settings(config: AtlasConfig = CONFIG) -> PodPMConfig:
    """The configured PM settings of the Fundamental L/S pod."""
    pm = config.pods[POD].pm
    assert pm is not None
    return pm


def pm_agent(fake: FakeLLM, config: AtlasConfig = CONFIG, **kwargs: Any) -> FundamentalPM:
    """The PM agent on `fake`."""
    kwargs.setdefault("traces", TraceStore())
    return FundamentalPM(LLMGateway(fake, config), config=config, **kwargs)


def fls_pod(
    fake: FakeLLM,
    config: AtlasConfig = CONFIG,
    *,
    book: dict[str, float] | None = None,
    **kwargs: Any,
) -> FundamentalLSPod:
    """The Fundamental L/S pod with its PM on `fake` and, when given, a book dated `DAY`."""
    return FundamentalLSPod(
        POD,
        config.pods[POD],
        pm_agent(fake, config),
        calendar=TradingCalendar(),
        sessions_per_year=config.quant.features.sessions_per_year,
        book=PodBook(POD, DAY, book) if book is not None else None,
        **kwargs,
    )


def decision(
    registry: ThesisRegistry, ticker: str, action: PMAction, reason: str = "Because."
) -> PMDecision:
    """A decision on `ticker` citing its current thesis."""
    record = registry.current(ticker)
    assert record is not None
    return PMDecision(
        ticker=ticker, action=action, reason=reason, evidence_ids=(thesis_evidence_id(record),)
    )


def draft(*decisions: PMDecision, rationale: str = "The book [E:pod:pnl].") -> PMDraft:
    """A PM answer."""
    return PMDraft(decisions=decisions, rationale=rationale)


def system_text(request: ProviderRequest) -> str:
    """The system message of a recorded request."""
    return request.messages[0].content


def user_text(request: ProviderRequest) -> str:
    """The user message of a recorded request."""
    return request.messages[1].content
