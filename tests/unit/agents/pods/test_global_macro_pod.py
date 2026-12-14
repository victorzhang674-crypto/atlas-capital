"""Stage 40 Task 4 (plan D5, R9-R14): the Global Macro pod end to end on a synthetic ETF lake
with planted trends, its PM on FakeLLM. The acceptance criteria: a valid proposal offline, and
the macro trend-conflict rule enforced."""

import json
from pathlib import Path
from typing import Any

import pytest
from etf_world import (
    AGENT,
    CONFIG,
    DAY,
    ETFS,
    NOBARS,
    POD,
    all_decided,
    build_macro_world,
    macro_pod,
    md,
    regime,
)
from pm_helpers import user_text

import atlas.agents.pods.global_macro as gm
from atlas.agents.pods.base import PodContext
from atlas.agents.pods.global_macro import GlobalMacroPod, MacroAction, global_macro_factory
from atlas.agents.pods.mandate import MandateRule, mandate_violations
from atlas.core.audit import AuditLog, EventType
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.quant.regime.state import RegimeState

SHARPE = CONFIG.quant.alpha.tsmom.sharpe_prior


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_macro_world(tmp_path_factory.mktemp("macro-pod"))


def _ctx(lake: Lake, **kwargs: Any) -> PodContext:
    kwargs.setdefault("regime", regime())
    return PodContext(DataView(lake, DAY, CONFIG), **kwargs)


def _check(report: Any, pod: GlobalMacroPod, lake: Lake) -> None:
    members = pod.universe_members(_ctx(lake))
    book = pod.book_on(DAY)
    assert mandate_violations(report.proposal, pod.mandate, universe=members, book=book) == ()


def test_a_valid_proposal_offline(lake: Lake) -> None:
    answer = all_decided(
        md("SPY", MacroAction.LONG, 0.8),
        md("TLT", MacroAction.SHORT, 0.6),
        md("XLE", MacroAction.LONG, 0.5),
    )
    pod = macro_pod(FakeLLM({AGENT: answer}))
    report = pod.propose_report(_ctx(lake))
    _check(report, pod, lake)
    proposal = report.proposal
    assert proposal.pod == POD and proposal.as_of == DAY and proposal.target_weights is None
    items = report.details["items"]
    views = {v.ticker: v for v in proposal.views}
    assert set(views) == {"SPY", "TLT", "XLE"}
    for ticker, conviction, side in (("SPY", 0.8, 1), ("TLT", 0.6, -1), ("XLE", 0.5, 1)):
        assert views[ticker].exp_return == pytest.approx(
            side * SHARPE * items[ticker]["vol"] * conviction
        )
        assert views[ticker].confidence == pytest.approx(conviction)
        assert views[ticker].horizon_days == 63
    assert items["SPY"]["blend"] == 1.0 and items["TLT"]["blend"] == -1.0
    assert items["EEM"]["blend"] == -1.0
    assert report.details["pm_status"] == "ok"
    assert report.details["ineligible"] == {NOBARS: "no volatility: cannot be sized"}
    assert report.details["regime"].startswith("Regime on 2024-05-01")


def test_the_trend_conflict_rule_end_to_end(lake: Lake) -> None:
    # SPY and XLE trend up strongly (blend +1): a 0.6 short is dropped, a 0.75 short kept.
    answer = all_decided(md("SPY", MacroAction.SHORT, 0.6), md("XLE", MacroAction.SHORT, 0.75))
    pod = macro_pod(FakeLLM({AGENT: answer}))
    report = pod.propose_report(_ctx(lake))
    _check(report, pod, lake)
    assert [v.ticker for v in report.proposal.views] == ["XLE"]
    rules = [(c.ticker, c.rule) for c in report.clips]
    assert ("SPY", MandateRule.POD_RULE) in rules
    assert report.details["against_trend"] == ["SPY"]


def test_a_held_etf_whose_view_breaks_the_rule_exits(lake: Lake) -> None:
    answer = all_decided(md("EEM", MacroAction.LONG, 0.69))
    pod = macro_pod(FakeLLM({AGENT: answer}), book={"EEM": 0.03})
    report = pod.propose_report(_ctx(lake))
    _check(report, pod, lake)
    assert report.proposal.views == () and report.proposal.exits == ("EEM",)


def test_hedges_carry_the_correlation_note(lake: Lake) -> None:
    answer = all_decided(
        md("TLT", MacroAction.SHORT, 0.8, hedge=True),  # corr -1 with SPY: stands
        md("UUP", MacroAction.LONG, 0.6, hedge=True),  # corr +1: the flag is dropped
    )
    pod = macro_pod(FakeLLM({AGENT: answer}))
    report = pod.propose_report(_ctx(lake))
    hedges = report.details["hedges"]
    assert set(hedges) == {"TLT"} and hedges["TLT"] == pytest.approx(-1.0)
    assert "hedge TLT: 126-session correlation to the benchmark -1.00" in report.proposal.rationale
    assert any(c.ticker == "UUP" and "hedge flag dropped" in c.detail for c in report.clips)
    assert {v.ticker for v in report.proposal.views} == {"TLT", "UUP"}


def test_the_prompt_shows_the_slate(lake: Lake) -> None:
    fake = FakeLLM({AGENT: all_decided()})
    macro_pod(fake).propose(_ctx(lake))
    user = user_text(fake.calls[0])
    for etf in ETFS:
        assert f"[E:trend:{etf}]" in user
    assert "listed hedge (flag may stand)" in user  # TLT
    assert "listed hedge (flag cannot stand)" in user  # UUP or GLD


def test_one_audit_event_per_proposal(lake: Lake, tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl")
    pod = macro_pod(FakeLLM({AGENT: all_decided(md("SPY"))}), audit=audit)
    with run_context(as_of=DAY):
        report = pod.propose_report(_ctx(lake))
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    (event,) = [json.loads(line) for line in lines]
    assert event["event_type"] == EventType.PROPOSAL and event["actor"] == POD
    assert event["payload"]["proposal"]["id"] == report.proposal.id
    assert event["payload"]["details"]["pm_status"] == "ok"
    assert event["payload"]["details"]["hedges"] == {}


def test_deterministic(lake: Lake) -> None:
    answer = all_decided(md("SPY"), md("TLT", MacroAction.SHORT, 0.7, hedge=True))
    one = macro_pod(FakeLLM({AGENT: answer})).propose_report(_ctx(lake))
    two = macro_pod(FakeLLM({AGENT: answer})).propose_report(_ctx(lake))
    assert one.proposal == two.proposal and one.clips == two.clips
    assert one.details == two.details


def test_a_failed_pm_opens_nothing_and_keeps_only_trend_supported_holds(lake: Lake) -> None:
    pod = macro_pod(FakeLLM(), book={"SPY": 0.05, "EEM": 0.02, "TLT": -0.03})
    report = pod.propose_report(_ctx(lake))
    _check(report, pod, lake)
    assert report.details["pm_status"] == "failed"
    assert report.details["pm_error"]
    assert {v.ticker for v in report.proposal.views} == {"SPY", "TLT"}
    assert report.proposal.exits == ("EEM",)  # held long against its down trend
    assert "PM failed" in report.proposal.rationale


def test_a_low_quality_answer_opens_nothing(lake: Lake) -> None:
    bad = all_decided(md("XLE", MacroAction.LONG, 0.9), md("QQQ"))
    fake = FakeLLM({AGENT: [bad, bad]})
    report = macro_pod(fake).propose_report(_ctx(lake))
    assert report.details["pm_status"] == "low_quality"
    assert report.proposal.views == ()


def test_the_regime_from_the_context_is_used(lake: Lake, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(view: DataView) -> RegimeState:
        raise AssertionError("regime_at must not be called")

    monkeypatch.setattr(gm, "regime_at", boom)
    fake = FakeLLM({AGENT: all_decided()})
    report = macro_pod(fake).propose_report(_ctx(lake, regime=regime(vol_regime="HIGH")))
    assert "volatility HIGH" in report.details["regime"]


def test_the_regime_is_computed_when_absent(lake: Lake, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[DataView] = []

    def compute(view: DataView) -> RegimeState:
        seen.append(view)
        return regime(trend_regime="DOWN")

    monkeypatch.setattr(gm, "regime_at", compute)
    report = macro_pod(FakeLLM({AGENT: all_decided()})).propose_report(_ctx(lake, regime=None))
    assert len(seen) == 1 and seen[0].day == DAY
    assert "trend DOWN" in report.details["regime"]


def test_a_regime_that_cannot_be_computed_is_shown_as_unavailable(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(view: DataView) -> RegimeState:
        raise DataError("no benchmark bars")

    monkeypatch.setattr(gm, "regime_at", fail)
    fake = FakeLLM({AGENT: all_decided()})
    report = macro_pod(fake).propose_report(_ctx(lake, regime=None))
    assert report.details["regime"] == "The regime is unavailable today: no benchmark bars."
    assert "[E:regime]" in user_text(fake.calls[0])


def test_the_trust_of_the_pm_scales_the_confidence(lake: Lake) -> None:
    pod = macro_pod(FakeLLM({AGENT: all_decided(md("SPY", MacroAction.LONG, 0.8))}))
    report = pod.propose_report(_ctx(lake, trust={AGENT: 0.5}))
    assert report.proposal.views[0].confidence == pytest.approx(0.4)
    assert report.details["trust"] == 0.5


def test_the_pod_refuses_a_missing_section_or_a_hedge_outside_the_universe() -> None:
    cfg = CONFIG.pods[POD]
    with pytest.raises(ConfigError, match="global_macro"):
        macro_pod(FakeLLM(), config=CONFIG).__class__(
            POD, cfg.model_copy(update={"global_macro": None}), macro_pod(FakeLLM()).pm
        )
    bad = cfg.model_copy(
        update={"global_macro": cfg.global_macro.model_copy(update={"hedges": ("TLT", "QQQ")})}  # type: ignore[union-attr]
    )
    with pytest.raises(ConfigError, match="QQQ"):
        GlobalMacroPod(POD, bad, macro_pod(FakeLLM()).pm, universe_tickers=(*ETFS, NOBARS))


def test_the_factory(lake: Lake) -> None:
    fake = FakeLLM({AGENT: all_decided(md("SPY"))})
    pod = global_macro_factory(LLMGateway(fake, CONFIG))(POD, CONFIG.pods[POD], CONFIG)
    assert isinstance(pod, GlobalMacroPod) and pod.pod_id == POD
    assert pod.propose(_ctx(lake)).views[0].ticker == "SPY"
    with pytest.raises(ConfigError, match="hedges"):
        bad = AtlasConfig.model_validate(
            CONFIG.model_dump(mode="python", exclude={"secrets", "profile"})
            | {
                "pods": {
                    **{k: v.model_dump(mode="python") for k, v in CONFIG.pods.items()},
                    POD: CONFIG.pods[POD].model_dump(mode="python")
                    | {"global_macro": {"hedges": ["QQQ"]}},
                }
            }
        )
        global_macro_factory(LLMGateway(FakeLLM(), bad))(POD, bad.pods[POD], bad)


def test_no_listed_etf_skips_the_pm(lake: Lake) -> None:
    fake = FakeLLM()
    cfg = CONFIG.pods[POD].model_copy(update={"universe": "empty_etfs"})
    pod = GlobalMacroPod(POD, cfg, macro_pod(fake).pm)
    ctx = _ctx(lake)
    object.__setattr__(pod, "universe_members", lambda c: frozenset())
    report = pod.propose_report(ctx)
    assert report.details["pm_status"] == "skipped" and fake.calls == []
    assert report.proposal.views == ()
