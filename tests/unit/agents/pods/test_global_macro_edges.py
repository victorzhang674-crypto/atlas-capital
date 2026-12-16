"""Stage 40 Task 10 (mutation testing, part 9): the Global Macro rules and pod edges that the
mutants of `global_macro.py` showed untested: the slate's hedge bound, the hedge correlations'
window and bad returns, the exact texts of `decide_macro` (rationale, exits, clips) and its
proposal id, the pod's TSMOM universe and blend, what it hands its PM (the exact inputs, the run
id, the lessons), its log lines and details, and the factory. Also the audit item A9 (the PM's
unused `book` input), removed."""

import inspect
import math
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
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
from pm_helpers import system_text, user_text
from structlog.testing import capture_logs

import atlas.agents.pods.global_macro as gm
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodBook, PodContext, proposal_id_for
from atlas.agents.pods.global_macro import (
    NO_VOL,
    REQUIRED_INPUTS,
    TOLERANCE,
    MacroAction,
    MacroDraft,
    MacroItem,
    MacroSlate,
    TrendRow,
    against_strong_trend,
    build_macro_slate,
    decide_macro,
    global_macro_factory,
    hedge_correlations,
    macro_evidence,
)
from atlas.agents.pods.mandate import Clip, MandateRule
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig, GlobalMacroPodConfig, UniverseConfig
from atlas.core.errors import LLMError
from atlas.core.storage import Lake
from atlas.core.types import AssetView, Direction, MacroOutlook
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway

CFG = GlobalMacroPodConfig()
SHARPE = 0.3


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_macro_world(tmp_path_factory.mktemp("macro-edges"))


def _ctx(lake: Lake, **kwargs: Any) -> PodContext:
    kwargs.setdefault("regime", regime())
    return PodContext(DataView(lake, DAY, CONFIG), **kwargs)


def test_the_pm_gets_exactly_the_inputs_it_reads(lake: Lake) -> None:
    # A9: the held sides are on the slate items; the `book` input was never read.
    assert "book" not in inspect.signature(macro_evidence).parameters
    assert REQUIRED_INPUTS == ("slate", "settings")
    pod = macro_pod(FakeLLM({AGENT: all_decided(md("SPY", MacroAction.LONG, 0.6))}))
    seen: list[dict[str, Any]] = []
    run = pod.pm.run
    pod.pm.run = lambda ctx: (seen.append(dict(ctx.inputs)), run(ctx))[1]  # type: ignore[method-assign]
    pod.propose_report(_ctx(lake))
    (inputs,) = seen
    assert set(inputs) == {"slate", "settings", "regime", "regime_error", "pnl", "outlook"}
    assert inputs["settings"] == CONFIG.pods["global_macro"].global_macro
    assert inputs["regime"] == regime() and inputs["regime_error"] is None
    assert inputs["pnl"] is None and inputs["outlook"] is None
    assert [i.ticker for i in inputs["slate"].items] == ["EEM", "GLD", "SPY", "TLT", "UUP", "XLE"]


# --- the slate and the hedge correlations ----------------------------------------------------


def _slate(**kwargs: Any) -> MacroSlate:
    fields: dict[str, Any] = {
        "members": ("GLD", "SPY", "TLT"),
        "book": PodBook.empty(POD, DAY),
        "trends": {},
        "vols": {"GLD": 0.15, "SPY": 0.16, "TLT": 0.12},
        "outlook": None,
        "outlook_low_quality": False,
        "hedges": ("GLD", "TLT"),
        "hedge_corrs": {"GLD": 0.1 + TOLERANCE, "SPY": 1.0, "TLT": -0.2},
        "cfg": CFG.model_copy(update={"hedge_max_corr": 0.1, "hedge_corr_window": 63}),
    }
    fields.update(kwargs)
    return build_macro_slate(**fields)


def test_the_slate_carries_the_hedge_bound_and_only_hedges_carry_a_correlation() -> None:
    slate = _slate()
    assert (slate.hedge_max_corr, slate.hedge_corr_window) == (0.1, 63)
    by = {i.ticker: i for i in slate.items}
    # a correlation exactly at the bound plus the tolerance still lets the flag stand
    assert by["GLD"].hedge_allowed and by["GLD"].hedge_corr == 0.1 + TOLERANCE
    # SPY is no listed hedge: a correlation given for it is not carried
    assert by["SPY"].hedge_corr is None and not by["SPY"].hedge
    assert by["TLT"].hedge_allowed


def _returns(n: int, **columns: list[float] | np.ndarray) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    spy = rng.normal(0, 0.01, n)
    data = {"SPY": spy, **{k: np.asarray(v, dtype=float) for k, v in columns.items()}}
    return pd.DataFrame(data, index=pd.RangeIndex(n))


def test_a_hedge_after_a_missing_or_a_short_one_is_still_computed() -> None:
    rng = np.random.default_rng(8)
    tlt = rng.normal(0, 0.01, 40)
    gappy = np.where(np.arange(40) % 2 == 0, np.nan, tlt)  # half the window: too few
    returns = _returns(40, TLT=tlt, GLD=gappy)
    out = hedge_correlations(returns, benchmark="SPY", hedges=["IEF", "GLD", "TLT"], window=40)
    assert out["IEF"] is None and out["GLD"] is None
    assert out["TLT"] == pytest.approx(float(returns["SPY"].corr(returns["TLT"])))


def test_exactly_the_least_coverage_is_enough() -> None:
    rng = np.random.default_rng(9)
    tlt = rng.normal(0, 0.01, 10)
    tlt[[0, 5]] = np.nan  # 8 of 10 sessions: exactly MIN_CORR_COVERAGE x window
    returns = _returns(10, TLT=tlt)
    out = hedge_correlations(returns, benchmark="SPY", hedges=["TLT"], window=10)
    pair = returns.dropna()
    assert out["TLT"] == pytest.approx(float(pair["SPY"].corr(pair["TLT"])))
    tlt[1] = np.nan  # 7 of 10: too few
    out = hedge_correlations(_returns(10, TLT=tlt), benchmark="SPY", hedges=["TLT"], window=10)
    assert out["TLT"] is None


def test_only_a_flat_series_has_no_correlation_not_a_unit_volatility_one() -> None:
    # Both series have a sample std of exactly 1.0 (mean 0, squares summing to 4 over 4 dof):
    # only a zero std means "flat" (mutation run 2: `hedge_correlations` m21, m23).
    spy = [-1.0, -1.0, 0.0, 1.0, 1.0]
    tlt = [-1.0, 0.0, -1.0, 1.0, 1.0]
    returns = pd.DataFrame({"SPY": spy, "TLT": tlt})
    assert returns.std().tolist() == [1.0, 1.0]
    out = hedge_correlations(returns, benchmark="SPY", hedges=["TLT"], window=5)
    assert out == {"TLT": pytest.approx(0.75)}


@pytest.mark.filterwarnings("ignore:invalid value encountered:RuntimeWarning")  # numpy on inf
def test_an_infinite_return_gives_no_correlation() -> None:
    # A bad print (a zero price) gives an infinite return: no correlation, the flag cannot stand.
    rng = np.random.default_rng(10)
    tlt = rng.normal(0, 0.01, 30)
    tlt[3] = math.inf
    out = hedge_correlations(_returns(30, TLT=tlt), benchmark="SPY", hedges=["TLT"], window=30)
    assert out == {"TLT": None}


def test_a_fail_safe_view_caps_its_confidence_at_one() -> None:
    # `TrendRow` does not bound its blend: an out-of-range one still gives a confidence of at
    # most 1 (mutation run 2: `trend_view` m14).
    item = MacroItem("SPY", 0.16, TrendRow(1.5, 0.03), held=0.05)
    view = gm.trend_view(item, horizon_days=63)
    assert view.confidence == 1.0 and view.exp_return == 0.03 and view.horizon_days == 63
    assert (
        gm.trend_view(MacroItem("SPY", 0.16, TrendRow(-0.6, -0.01)), horizon_days=5).confidence
        == 0.6
    )


def test_a_trend_exactly_at_the_shifted_bound_is_strong() -> None:
    trend = TrendRow(blend=0.5 - TOLERANCE, exp_return=0.01)
    assert against_strong_trend(-1, trend, strong=0.5) is True


# --- the decision -------------------------------------------------------------------------------

ITEMS = (
    MacroItem("EEM", 0.2, TrendRow(-1.0, -0.04)),
    MacroItem("GLD", 0.15, TrendRow(0.25, 0.01), hedge=True, hedge_corr=-0.1, hedge_allowed=True),
    MacroItem("SPY", 0.16, TrendRow(1.0, 0.048), held=0.05),
    MacroItem("TLT", 0.12, TrendRow(-0.25, -0.01), hedge=True, hedge_corr=-0.4, hedge_allowed=True),
    MacroItem("UUP", 0.08, TrendRow(-0.75, -0.02), held=0.02),
    MacroItem("XLE", 0.25, TrendRow(0.75, 0.05), held=-0.01),
)
SLATE = MacroSlate(items=ITEMS, hedge_corr_window=126, hedge_max_corr=0.0)


def _decide(
    draft: MacroDraft | None, status: str = "ok", settings: GlobalMacroPodConfig = CFG
) -> Any:
    return decide_macro(
        POD, DAY, SLATE, draft, status=status, cfg=settings, trust=1.0, sharpe_prior=SHARPE
    )


def test_the_rationale_clips_and_proposal_id_are_exact() -> None:
    draft = MacroDraft(
        decisions=(
            md("EEM", MacroAction.LONG, 0.5),  # against a strong down trend: dropped
            md("GLD", MacroAction.LONG, 0.4, hedge=True),
            md("SPY", MacroAction.SHORT, 0.5),  # held long, against a strong up trend: exits
            md("TLT", MacroAction.LONG, 0.6, hedge=True),
            md("UUP", MacroAction.NONE, 0.0),  # held: exits on the PM's reason
            md("XLE", MacroAction.SHORT, 0.7 - TOLERANCE),  # exactly the shifted bound: kept
        ),
        rationale="  The book [E:pod:pnl].  ",
    )
    proposal, clips, details = _decide(draft)
    assert proposal.id == proposal_id_for(POD, DAY)
    assert proposal.rationale == (
        "The book [E:pod:pnl].\n"
        "Hedges: hedge GLD: 126-session correlation to the benchmark -0.10; hedge TLT: "
        "126-session correlation to the benchmark -0.40\n"
        "Against the trend, dropped: EEM, SPY\n"
        "Exits: SPY (view against a strong trend dropped); UUP (PM: Why UUP.)"
    )
    assert clips == (
        Clip(
            "EEM",
            MandateRule.POD_RULE,
            "long view against a strong trend (blend -1.00) needs conviction >= 0.70, got "
            "0.50: dropped",
        ),
        Clip(
            "SPY",
            MandateRule.POD_RULE,
            "short view against a strong trend (blend +1.00) needs conviction >= 0.70, got "
            "0.50: dropped",
        ),
    )
    assert [v.ticker for v in proposal.views] == ["GLD", "TLT", "XLE"]
    assert proposal.exits == ("SPY", "UUP")
    assert details == {"hedges": {"GLD": -0.1, "TLT": -0.4}, "against_trend": ["EEM", "SPY"]}


@pytest.mark.parametrize(
    ("status", "said"),
    [("failed", "failed"), ("low_quality", "low_quality")],
)
def test_the_fail_safe_names_the_pms_status(status: str, said: str) -> None:
    proposal, _, _ = _decide(None, status=status)
    reason = f"fail safe (PM {said}): the trend does not support the held side"
    assert proposal.rationale == (
        f"PM {status}: no new views; holds kept only where the trend supports them.\n"
        f"Exits: UUP ({reason}); XLE ({reason})"
    )
    assert [v.ticker for v in proposal.views] == ["SPY"]  # its up trend supports the long


def test_a_held_etf_left_out_of_an_ok_answer_is_undecided() -> None:
    draft = MacroDraft(decisions=(md("EEM", MacroAction.NONE, 0.0),), rationale="Brief.")
    proposal, _, _ = _decide(draft)
    reason = "fail safe (PM undecided): the trend does not support the held side"
    assert proposal.rationale == f"Brief.\nExits: UUP ({reason}); XLE ({reason})"


def test_nothing_to_say_is_no_views() -> None:
    proposal, clips, details = decide_macro(
        POD,
        DAY,
        MacroSlate(),
        None,
        status="ok",
        cfg=CFG,
        trust=1.0,
        sharpe_prior=SHARPE,
    )
    assert proposal.rationale == "No views." and proposal.views == () and clips == ()
    assert details == {"hedges": {}, "against_trend": []}


def test_the_rationale_is_clipped_at_the_limit() -> None:
    settings = CFG.model_copy(update={"rationale_max_chars": 100})
    exact = "x" * 100
    proposal, _, _ = _decide(MacroDraft(decisions=(), rationale=exact), settings=settings)
    assert proposal.rationale.split("\n")[0] == exact
    spaced = "a" * 95 + "     " + "b" * 20  # the cut falls in the spaces: they are dropped
    proposal, _, _ = _decide(MacroDraft(decisions=(), rationale=spaced), settings=settings)
    assert proposal.rationale.split("\n")[0] == "a" * 95 + "…"


# --- the pod ----------------------------------------------------------------------------------


def _config(**changes: Any) -> AtlasConfig:
    dump = CONFIG.model_dump(mode="python", exclude={"secrets", "profile"})
    for path, value in changes.items():
        node = dump
        *parents, leaf = path.split(".")
        for key in parents:
            node = node[key]
        node[leaf] = value
    return AtlasConfig.model_validate(dump)


def test_the_trend_is_read_on_the_pods_universe_whatever_the_tsmom_universe(lake: Lake) -> None:
    universes = dict(CONFIG.data.universes)
    universes["spy_only"] = UniverseConfig(description="one ETF", tickers=("SPY",))
    cfg = _config(
        **{
            "data.universes": {k: v.model_dump(mode="python") for k, v in universes.items()},
            "quant.alpha.tsmom.universe": "spy_only",
        }
    )
    pod = macro_pod(FakeLLM({AGENT: all_decided()}), cfg)
    report = pod.propose_report(PodContext(DataView(lake, DAY, cfg), regime=regime()))
    blends = {t: i["blend"] for t, i in report.details["items"].items()}
    assert blends == {"EEM": -1.0, "GLD": 1.0, "SPY": 1.0, "TLT": -1.0, "UUP": 1.0, "XLE": 1.0}


class _Model:
    def __init__(self, config: Any) -> None:
        self.config = config

    def predict(self, view: DataView) -> pd.DataFrame:
        return pd.DataFrame(
            {"score": -0.3, "confidence": 0.5, "exp_return_ann": -0.02},
            index=pd.Index(["SPY", "TLT"], name="ticker"),
        )


def test_the_blend_is_the_sign_of_the_score_times_the_confidence(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gm, "TSMOMModel", _Model)
    report = macro_pod(FakeLLM({AGENT: all_decided()})).propose_report(_ctx(lake))
    blends = {t: i["blend"] for t, i in report.details["items"].items()}
    assert blends == {"EEM": None, "GLD": None, "SPY": -0.5, "TLT": -0.5, "UUP": None, "XLE": None}


def test_the_outlook_of_the_context_reaches_the_slate(lake: Lake) -> None:
    outlook = MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle.",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("recession",),
        asset_views=(
            AssetView(etf="SPY", direction=Direction.LONG, conviction=0.6, horizon_days=63),
        ),
        sector_tilts={},
        risk_appetite=0.35,
        evidence=("macro:1",),
    )
    fake = FakeLLM({AGENT: all_decided()})
    macro_pod(fake).propose_report(_ctx(lake, outlook=outlook))
    user = user_text(fake.calls[0])
    assert "- SPY: trend +1.00 (strong up), vol" in user and "economist LONG 0.60" in user

    class _Failed:
        output, low_quality = outlook, True

    fake = FakeLLM({AGENT: all_decided()})
    macro_pod(fake).propose_report(_ctx(lake, outlook=_Failed()))
    user, system = user_text(fake.calls[0]), system_text(fake.calls[0])
    assert "economist LONG" not in user and "failed its checks" in user
    assert "(withheld today: the outlook failed its checks)" in system


def test_the_pm_gets_the_run_the_lessons_the_pnl_and_the_regime(lake: Lake) -> None:
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    lesson = "Macro lesson: hedges drifted into equity beta."
    memory.add_lesson(AGENT, lesson, created_at=datetime(2024, 4, 1, tzinfo=UTC))
    traces = TraceStore()
    fake = FakeLLM({AGENT: all_decided()})
    pm = gm.GlobalMacroPM(LLMGateway(fake, CONFIG), config=CONFIG, traces=traces)
    pod = gm.GlobalMacroPod(POD, CONFIG.pods[POD], pm)
    pod.tracker.mark(DAY, Decimal("1000000"))
    pod.propose_report(_ctx(lake, run_id="run-40", memory=memory, regime=regime(risk_scalar=0.7)))
    user = user_text(fake.calls[0])
    assert lesson in user
    assert "Pod P&L since inception 0; drawdown from its high-water mark 0.0%." in user
    assert "risk scalar 0.70." in user
    (trace,) = traces.traces(AGENT)
    assert trace.run_id == "run-40"


def test_without_a_failure_the_pm_error_is_none(lake: Lake) -> None:
    # `pm_error` is None unless the PM failed, not an empty string (mutation run 2: `draft` m72).
    report = macro_pod(FakeLLM({AGENT: all_decided()})).propose_report(_ctx(lake))
    assert report.details["pm_status"] == "ok" and report.details["pm_error"] is None


def test_an_llm_error_is_reported_and_logged(lake: Lake) -> None:
    def fail(request: Any) -> Any:
        raise LLMError("the model is down")

    pod = macro_pod(FakeLLM({AGENT: fail}))
    with capture_logs() as logs:
        report = pod.propose_report(_ctx(lake))
    assert report.details["pm_status"] == "failed"
    error = report.details["pm_error"]
    assert "the model is down" in error
    assert {
        "event": "pod.pm_failed",
        "pod": POD,
        "as_of": DAY.isoformat(),
        "error": error,
        "log_level": "error",
    } in logs


def test_the_details_name_each_item_and_the_forced_exits(lake: Lake) -> None:
    pod = macro_pod(FakeLLM({AGENT: all_decided()}), book={"SPY": 0.05, NOBARS: 0.01})
    report = pod.propose_report(_ctx(lake))
    items = report.details["items"]
    assert set(items) == set(ETFS)
    assert set(items["SPY"]) == {"blend", "vol", "held"} and items["SPY"]["held"] == 0.05
    assert items["SPY"]["blend"] == 1.0 and items["SPY"]["vol"] > 0
    assert report.details["forced_exits"] == {NOBARS: NO_VOL}
    assert report.details["ineligible"] == {NOBARS: NO_VOL}
    assert NOBARS in report.proposal.exits


def test_an_etf_blocked_by_data_quality_has_no_vol_and_is_ineligible(tmp_path: Any) -> None:
    """An ETF with a `critical` data-quality issue is left out of the features (DataView rule):
    `etf_trends` gives it an unknown (NaN) vol, never a crash (mutation run 2: `etf_trends` m32,
    m34 read the missing column as `None`). The pod never lists it: the view's universe leaves
    it out, so a held one is exited by the mandate as outside the universe."""
    lake = build_macro_world(tmp_path)
    bars = lake.read_table("prices_daily", filters=[("symbol", "in", ["XLE"])])
    last = bars["date"] == bars["date"].max()
    bars.loc[last, ["open", "high", "low", "close", "adj_close"]] = 0.0  # nonpositive: critical
    lake.write_table("prices_daily", bars, mode="upsert")
    view = DataView(lake, DAY, CONFIG)
    assert "XLE" in view.blocked
    _, vols = gm.etf_trends(view, sorted(ETFS), CONFIG.quant.alpha.tsmom)
    assert math.isnan(vols["XLE"]) and vols["SPY"] > 0
    assert "XLE" not in view.universe("macro_etfs")
    answer = MacroDraft(
        decisions=tuple(md(t, MacroAction.NONE, 0.0) for t in ETFS if t != "XLE"),
        rationale="The book [E:pod:pnl].",
    )
    pod = macro_pod(FakeLLM({AGENT: answer}), book={"XLE": 0.02})
    report = pod.propose_report(_ctx(lake))
    assert report.details["pm_status"] == "ok"
    assert "XLE" not in report.details["items"]
    assert report.details["ineligible"] == {NOBARS: NO_VOL}
    assert "XLE" in report.proposal.exits
    assert [(c.ticker, c.rule) for c in report.clips] == [("XLE", MandateRule.EXIT_ADDED)]


def test_without_a_trend_row_the_blend_is_none(lake: Lake, monkeypatch: pytest.MonkeyPatch) -> None:
    trends, vols = gm.etf_trends(
        DataView(lake, DAY, CONFIG),
        sorted(ETFS),
        CONFIG.quant.alpha.tsmom,
    )
    monkeypatch.setattr(
        gm, "etf_trends", lambda *a: ({k: v for k, v in trends.items() if k != "XLE"}, vols)
    )
    report = macro_pod(FakeLLM({AGENT: all_decided()})).propose_report(_ctx(lake))
    assert report.details["items"]["XLE"]["blend"] is None


def test_the_factory_builds_the_pm_on_the_atlas_config_with_its_kwargs(lake: Lake) -> None:
    # No repair round in this config: a bad answer is low quality at once.
    cfg = CONFIG.model_copy(
        update={"agents": CONFIG.agents.model_copy(update={"evidence_repair_retries": 0})}
    )
    bad = MacroDraft(decisions=(md("SPY"),), rationale="Only SPY [E:pod:pnl].")  # others missing
    fake = FakeLLM({AGENT: bad})
    traces = TraceStore()
    pod = global_macro_factory(LLMGateway(fake, cfg), traces=traces)(POD, cfg.pods[POD], cfg)
    report = pod.propose_report(PodContext(DataView(lake, DAY, cfg), regime=regime()))
    assert report.details["pm_status"] == "low_quality" and len(fake.calls) == 1
    assert len(traces.traces(AGENT)) == 1


@pytest.mark.parametrize("universe", ["sp500", "not_a_universe"])
def test_the_factory_checks_hedges_only_against_a_static_universe(universe: str) -> None:
    config = CONFIG.pods[POD].model_copy(update={"universe": universe})
    pod = global_macro_factory(LLMGateway(FakeLLM(), CONFIG))(POD, config, CONFIG)
    assert isinstance(pod, gm.GlobalMacroPod) and pod.universe == universe
