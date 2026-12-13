"""Stage 38 Task 8 (plan D7, R7): the Fundamental L/S pod: the registry read point in time, the
PM called only when there is something to decide, fail-safe statuses, the audit event."""

import json
from pathlib import Path
from typing import Any

import pytest
from pm_helpers import AGENT, CONFIG, POD, decision, draft, fls_pod, pm_agent, settings
from pod_world import DAY, finish, make_thesis, registry_with, view_of
from structlog.testing import capture_logs

from atlas.agents.pods.base import PodContext
from atlas.agents.pods.fundamental_ls import (
    FundamentalLSPod,
    PMAction,
    annualised,
    fundamental_ls_factory,
)
from atlas.agents.pods.mandate import MandateRule, mandate_violations
from atlas.core.audit import AuditLog, EventType
from atlas.core.calendar import TradingCalendar
from atlas.core.errors import BudgetExceeded, ConfigError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.core.types import Direction, ThesisStatus
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest

THRESHOLD = settings().min_conviction_open


def _ctx(lake: Lake, registry: Any, **kw: Any) -> PodContext:
    return PodContext(view_of(lake), registry=registry, **kw)


def _check(pod: FundamentalLSPod, lake: Lake, proposal: Any) -> None:
    universe = frozenset(view_of(lake).universe("sp500"))
    assert mandate_violations(proposal, pod.mandate, universe=universe, book=pod.book_on(DAY)) == ()


def test_nothing_to_decide_makes_no_llm_call(pod_lake: Lake) -> None:
    registry = registry_with(make_thesis("JPM", Direction.FLAT, 0.9))
    fake = FakeLLM()
    report = fls_pod(fake).propose_report(_ctx(pod_lake, registry))
    assert fake.calls == []
    assert report.details["pm_status"] == "skipped"
    assert report.proposal.views == () and report.proposal.exits == ()
    assert report.proposal.rationale.startswith("PM skipped: no new positions.")
    assert report.details["ineligible"] == {"JPM": "thesis is FLAT"}


def test_the_pm_opens_and_holds_with_numbers_from_the_theses(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6),
        make_thesis("XOM", Direction.SHORT, 0.7, p50=-0.05, horizon_days=42),
        make_thesis("CVX", Direction.LONG, 0.5),
        make_thesis("PFE", Direction.LONG, THRESHOLD - 0.05),
        make_thesis("ZZZ", Direction.LONG, 0.9),
    )
    fake = FakeLLM(
        {
            AGENT: draft(
                decision(registry, "AAPL", PMAction.HOLD),
                decision(registry, "XOM", PMAction.OPEN),
                decision(registry, "CVX", PMAction.SKIP),
            )
        }
    )
    pod = fls_pod(fake, book={"AAPL": 0.03})
    report = pod.propose_report(_ctx(pod_lake, registry, trust={"research_director": 0.5}))
    views = {v.ticker: v for v in report.proposal.views}
    assert set(views) == {"AAPL", "XOM"}
    assert views["XOM"].exp_return == pytest.approx(annualised(-0.05, 42, sessions_per_year=252))
    assert views["XOM"].confidence == pytest.approx(0.35)  # conviction x trust
    assert views["XOM"].horizon_days == 42
    assert views["AAPL"].confidence == pytest.approx(0.30)
    assert report.details == {
        "pm_status": "ok",
        "pm_error": None,
        "trust": 0.5,
        "forced_exits": {},
        "candidates": ["XOM", "CVX"],
        "ineligible": {
            "PFE": f"conviction {THRESHOLD - 0.05} below the open threshold {THRESHOLD}",
            "ZZZ": "outside the pod universe",
        },
    }
    assert report.clips == ()
    _check(pod, pod_lake, report.proposal)


def test_default_trust_applies_when_none_is_known(pod_lake: Lake) -> None:
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.7))
    fake = FakeLLM({AGENT: draft(decision(registry, "XOM", PMAction.OPEN))})
    report = fls_pod(fake).propose_report(_ctx(pod_lake, registry))
    assert report.details["trust"] == settings().default_trust == 1.0
    assert report.proposal.views[0].confidence == pytest.approx(0.7)


def test_the_registry_is_read_point_in_time(pod_lake: Lake) -> None:
    late = make_thesis("AAPL", Direction.LONG, 0.9, as_of=TradingCalendar().next_session(DAY))
    registry = registry_with(late)
    fake = FakeLLM()
    report = fls_pod(fake, book={"AAPL": 0.02}).propose_report(_ctx(pod_lake, registry))
    assert fake.calls == []
    assert report.proposal.exits == ("AAPL",)
    assert report.details["forced_exits"] == {"AAPL": "no thesis"}


def test_an_invalidated_held_thesis_exits_whatever_the_pm_says(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("XOM", Direction.SHORT, 0.9), make_thesis("CVX", Direction.LONG, 0.6)
    )
    finish(registry, "XOM", ThesisStatus.INVALIDATED)
    open_cvx = decision(registry, "CVX", PMAction.OPEN)
    fake = FakeLLM({AGENT: draft(open_cvx)})
    pod = fls_pod(fake, book={"XOM": -0.02})
    report = pod.propose_report(_ctx(pod_lake, registry))
    assert report.proposal.exits == ("XOM",)
    assert [v.ticker for v in report.proposal.views] == ["CVX"]
    assert "XOM (thesis INVALIDATED)" in report.proposal.rationale
    _check(pod, pod_lake, report.proposal)


def test_a_failed_pm_opens_nothing_keeps_holds_and_forced_exits(
    pod_lake: Lake, tmp_path: Path
) -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6),
        make_thesis("XOM", Direction.SHORT, 0.8),
        make_thesis("JPM", Direction.LONG, 0.6),
    )
    finish(registry, "JPM", ThesisStatus.EXPIRED)
    fake = FakeLLM(
        {
            AGENT: BudgetExceeded(
                "daily LLM budget of 2.00 USD reached", scope="daily_usd", limit=2.0, spent=2.0
            )
        }
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    pod = fls_pod(fake, book={"AAPL": 0.03, "JPM": 0.01}, audit=audit)
    with run_context(as_of=DAY), capture_logs() as logs:
        report = pod.propose_report(_ctx(pod_lake, registry))
    assert report.details["pm_status"] == "failed"
    assert "daily LLM budget" in report.details["pm_error"]
    assert [v.ticker for v in report.proposal.views] == ["AAPL"]
    assert report.proposal.exits == ("JPM",)
    assert report.proposal.rationale.startswith("PM failed: no new positions.")
    failed = [e for e in logs if e["event"] == "pod.pm_failed"]
    assert len(failed) == 1 and failed[0]["log_level"] == "error" and failed[0]["pod"] == POD
    (event,) = [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert event["event_type"] == EventType.PROPOSAL and event["actor"] == POD
    assert event["payload"]["details"]["pm_status"] == "failed"
    assert event["payload"]["details"]["forced_exits"] == {"JPM": "thesis EXPIRED"}
    assert event["payload"]["proposal"]["exits"] == ["JPM"]


def test_a_bug_in_the_pm_run_propagates(pod_lake: Lake) -> None:
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.8))

    def broken(request: ProviderRequest) -> Any:
        raise ValueError("a bug, not an LLM failure")

    with pytest.raises(ValueError, match="a bug"):
        fls_pod(FakeLLM({AGENT: broken})).propose(_ctx(pod_lake, registry))


def test_a_low_quality_answer_opens_nothing_but_its_exits_stand(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6), make_thesis("XOM", Direction.SHORT, 0.8)
    )
    # XOM is opened, AAPL exited, but the decision on XOM cites no thesis: low quality.
    bad_open = decision(registry, "XOM", PMAction.OPEN).model_copy(
        update={"evidence_ids": ("pod:pnl",)}
    )
    fake = FakeLLM({AGENT: draft(decision(registry, "AAPL", PMAction.EXIT), bad_open)})
    report = fls_pod(fake, book={"AAPL": 0.03}).propose_report(_ctx(pod_lake, registry))
    assert len(fake.calls) == 2  # the repair turn was tried
    assert report.details["pm_status"] == "low_quality"
    assert report.proposal.views == ()
    assert report.proposal.exits == ("AAPL",)


def test_the_model_cannot_open_an_ineligible_name(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("XOM", Direction.SHORT, 0.8),
        make_thesis("CVX", Direction.LONG, THRESHOLD - 0.1),
    )
    rogue = decision(registry, "CVX", PMAction.OPEN)
    fake = FakeLLM({AGENT: draft(decision(registry, "XOM", PMAction.SKIP), rogue)})
    report = fls_pod(fake).propose_report(_ctx(pod_lake, registry))
    assert report.details["pm_status"] == "low_quality"
    assert report.proposal.views == ()


def test_the_pod_needs_a_registry_and_a_pm_section(pod_lake: Lake) -> None:
    with pytest.raises(ConfigError, match="needs a thesis registry"):
        fls_pod(FakeLLM()).propose(PodContext(view_of(pod_lake)))
    no_pm = CONFIG.pods[POD].model_copy(update={"pm": None})
    with pytest.raises(ConfigError, match="needs a `pm` section"):
        FundamentalLSPod(
            POD, no_pm, pm_agent(FakeLLM()), calendar=TradingCalendar(), sessions_per_year=252
        )


def test_sessions_per_year_must_be_positive() -> None:
    with pytest.raises(ValueError, match="sessions_per_year"):
        FundamentalLSPod(
            POD,
            CONFIG.pods[POD],
            pm_agent(FakeLLM()),
            calendar=TradingCalendar(),
            sessions_per_year=0,
        )


def test_the_factory_builds_the_pod_from_the_config(tmp_path: Path) -> None:
    cfg = CONFIG.model_copy(
        update={
            "quant": CONFIG.quant.model_copy(
                update={
                    "features": CONFIG.quant.features.model_copy(update={"sessions_per_year": 250})
                }
            )
        }
    )
    audit = AuditLog(tmp_path / "audit.jsonl")
    pod = fundamental_ls_factory(LLMGateway(FakeLLM(), cfg), audit=audit)(POD, cfg.pods[POD], cfg)
    assert isinstance(pod, FundamentalLSPod)
    assert pod.sessions_per_year == 250
    assert pod.audit is audit and pod.pm.audit is audit
    assert pod.settings == cfg.pods[POD].pm


def test_sectors_feed_the_pairing_rule(pod_lake: Lake) -> None:
    # Two slots after one hold: the Energy pair (CVX long, XOM short) beats a stronger single.
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.9),
        make_thesis("XOM", Direction.SHORT, 0.6),
        make_thesis("CVX", Direction.LONG, 0.6),
        make_thesis("NVDA", Direction.LONG, 0.95),
    )
    cfg = CONFIG.model_copy(
        update={
            "pods": {
                **CONFIG.pods,
                POD: CONFIG.pods[POD].model_copy(
                    update={"mandate": CONFIG.pods[POD].mandate.model_copy(update={"max_names": 3})}
                ),
            }
        }
    )
    fake = FakeLLM(
        {
            AGENT: draft(
                decision(registry, "AAPL", PMAction.HOLD),
                decision(registry, "XOM", PMAction.OPEN),
                decision(registry, "CVX", PMAction.OPEN),
                decision(registry, "NVDA", PMAction.OPEN),
            )
        }
    )
    pod = fls_pod(fake, cfg, book={"AAPL": 0.02})
    report = pod.propose_report(_ctx(pod_lake, registry))
    assert [v.ticker for v in report.proposal.views] == ["AAPL", "CVX", "XOM"]
    assert [(c.ticker, c.rule) for c in report.clips] == [("NVDA", MandateRule.POD_RULE)]
    _check(pod, pod_lake, report.proposal)
