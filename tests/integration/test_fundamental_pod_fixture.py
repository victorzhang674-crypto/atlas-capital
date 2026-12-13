"""Stage 38 Task 9 (brief Task 3: "Integration: theses from fixture → proposal"; plan Task 9).

The three theses the Research Director recorded as of 2024-05-01 (Stage 36 bundles: AAPL LONG
0.55, JPM FLAT 0.25, XOM LONG 0.45) are published into a `ThesisRegistry` with the Director's
own notes, entry prices and review dates. The Fundamental L/S pod is built from the shipped
`config/pods/*.yaml` through the pod registry, on a lake merged from the three bundles' recorded
slices (real instruments, sectors, S&P 500 membership and prices, rows known at the as-of
only), and its PM runs on a FakeLLM that opens every candidate and holds every holding it is
shown. No main lake, key or provider call.

The open threshold is read from the config (calibrated to 0.40 in plan D11), never written
here: with it AAPL and XOM open and JPM, a FLAT thesis, does not. At the brief's original 0.55
only AAPL opens, exactly at the threshold. Every proposal satisfies the mandate."""

import json
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from atlas.agents.director import publication_note
from atlas.agents.pods import (
    FundamentalLSPod,
    PMAction,
    PMDecision,
    PMDraft,
    PodBook,
    PodContext,
    build_pods,
    fundamental_ls_factory,
    mandate_violations,
)
from atlas.agents.pods.fundamental_ls import TOLERANCE, annualised, thesis_evidence_id
from atlas.agents.thesis.context import latest_close
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig, load_config
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.types import Direction, InvestmentThesis
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.schemas import ProviderRequest
from atlas.orchestration.replay import FIXTURES, bundle_name

pytestmark = pytest.mark.integration

DAY = date(2024, 5, 1)
SYMBOLS = ("AAPL", "JPM", "XOM")
POD = "fundamental_ls"
AGENT = "fundamental_ls_pm"
TABLES = ("instruments", "index_membership", "prices_daily")


# --- the recorded fixtures -----------------------------------------------------------------------


def _bundle(symbol: str) -> Path:
    return FIXTURES / bundle_name(symbol, DAY)


def recorded_thesis(symbol: str) -> InvestmentThesis:
    """The thesis the Director published in the Stage 36 recording of `symbol`."""
    text = (_bundle(symbol) / "expected_thesis.json").read_text(encoding="utf-8")
    return InvestmentThesis.model_validate_json(text)


def recorded_run(symbol: str) -> dict[str, Any]:
    """The recording's `run.json` (entry price, review date)."""
    return dict(json.loads((_bundle(symbol) / "run.json").read_text(encoding="utf-8")))


def recorded_note(symbol: str) -> str:
    """The note the Director published with the thesis, rebuilt from its recorded answer."""
    lines = (_bundle(symbol) / "llm_cache.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1  # the Director's one call
    content = json.loads(lines[0])["response"]["content"]
    return publication_note(DirectorDraft.model_validate_json(content))


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    """One lake holding the instruments, index membership and prices of the three Director
    slices (each recorded with the rows known at the as-of only)."""
    merged = Lake(tmp_path_factory.mktemp("fixture-lake"), registry=DEFAULT_REGISTRY.copy())
    for symbol in SYMBOLS:
        source = Lake(_bundle(symbol) / "lake")
        for table in TABLES:
            merged.write_table(table, source.read_table(table), mode="upsert")
    return merged


@pytest.fixture(scope="module")
def config(tmp_path_factory: pytest.TempPathFactory, repo_root: Path) -> AtlasConfig:
    """The shipped configuration (a copy of `config/`, so no `.env` is read)."""
    target = tmp_path_factory.mktemp("repo") / "config"
    shutil.copytree(repo_root / "config", target)
    return load_config("dev", config_dir=target)


def publish_recorded() -> ThesisRegistry:
    """A registry holding the three recorded theses, published as the Director did."""
    registry = ThesisRegistry()
    for symbol in SYMBOLS:
        run = recorded_run(symbol)
        registry.publish(
            recorded_thesis(symbol),
            entry_price=float(run["entry_price"]),
            entry_day=DAY,
            review_due=date.fromisoformat(run["review_due"]),
            run_id=None,
            note=recorded_note(symbol),
        )
    return registry


# --- a PM that opens every candidate it is shown -------------------------------------------------

_LINE = re.compile(r"^- (?P<ticker>[A-Z.]+): .*\[E:(?P<evidence>thesis:[^\]]+)\]$")


def _listed(text: str, start: str, end: str) -> list[tuple[str, str]]:
    section = text.split(start, 1)[1].split(end, 1)[0]
    return [
        (m["ticker"], m["evidence"])
        for line in section.splitlines()
        if (m := _LINE.match(line.strip()))
    ]


def open_everything(request: ProviderRequest) -> PMDraft:
    """The PM's answer: OPEN for every candidate and HOLD for every holding in the prompt,
    each citing the thesis id shown with the name."""
    user = request.messages[1].content
    candidates = _listed(user, "Candidates (OPEN or SKIP):", "Holdings (HOLD or EXIT):")
    holds = _listed(user, "Holdings (HOLD or EXIT):", "Forced exits")
    decisions = [
        PMDecision(ticker=t, action=PMAction.OPEN, reason="Supported.", evidence_ids=(e,))
        for t, e in candidates
    ] + [
        PMDecision(ticker=t, action=PMAction.HOLD, reason="Intact.", evidence_ids=(e,))
        for t, e in holds
    ]
    return PMDraft(decisions=tuple(decisions), rationale="Act on the theses [E:pod:pnl].")


def build_pod(
    config: AtlasConfig, fake: FakeLLM, book: dict[str, float] | None = None
) -> FundamentalLSPod:
    """The Fundamental L/S pod from the config through the pod registry, its PM on `fake`."""
    factory = fundamental_ls_factory(LLMGateway(fake, config), traces=TraceStore())
    pod = build_pods(config, {POD: factory}).get(POD)
    assert isinstance(pod, FundamentalLSPod)
    if book is not None:
        pod.set_book(PodBook(POD, DAY, book))
    return pod


def with_threshold(config: AtlasConfig, threshold: float) -> AtlasConfig:
    """`config` with another open threshold (validated)."""
    data = config.model_dump()
    data["pods"][POD]["pm"]["min_conviction_open"] = threshold
    return AtlasConfig.model_validate(data)


def check_mandate(pod: FundamentalLSPod, view: DataView, proposal: Any) -> None:
    universe = frozenset(view.universe(pod.universe))
    assert mandate_violations(proposal, pod.mandate, universe=universe, book=pod.book_on(DAY)) == ()


# --- tests ---------------------------------------------------------------------------------------


def test_the_fixtures_hold_the_theses_the_brief_names() -> None:
    got = {s: (recorded_thesis(s).direction, recorded_thesis(s).conviction) for s in SYMBOLS}
    assert got == {
        "AAPL": (Direction.LONG, 0.55),
        "JPM": (Direction.FLAT, 0.25),
        "XOM": (Direction.LONG, 0.45),
    }


def test_the_merged_lake_is_the_directors_view(lake: Lake) -> None:
    view = DataView(lake, DAY)
    assert sorted(view.universe("sp500")) == list(SYMBOLS)
    assert {s: view.sector(s) for s in SYMBOLS} == {
        "AAPL": "Information Technology",
        "JPM": "Financials",
        "XOM": "Energy",
    }
    for symbol in SYMBOLS:  # the entry price each recording published
        assert latest_close(view, symbol) == pytest.approx(recorded_run(symbol)["entry_price"])


def test_with_the_configured_threshold_aapl_and_xom_open_and_jpm_does_not(
    lake: Lake, config: AtlasConfig
) -> None:
    pm = config.pods[POD].pm
    assert pm is not None
    threshold = pm.min_conviction_open
    theses = {s: recorded_thesis(s) for s in SYMBOLS}
    opens = {
        s
        for s, t in theses.items()
        if t.direction is not Direction.FLAT and t.conviction >= threshold - TOLERANCE
    }
    assert opens == {"AAPL", "XOM"}  # plan D11: the calibrated threshold (0.40)

    registry = publish_recorded()
    fake = FakeLLM({AGENT: open_everything})
    pod = build_pod(config, fake)
    view = DataView(lake, DAY)
    report = pod.propose_report(PodContext(view, registry=registry))

    assert len(fake.calls) == 1
    assert report.details["pm_status"] == "ok"
    assert report.details["candidates"] == ["AAPL", "XOM"]  # strongest confidence first
    assert report.details["ineligible"] == {"JPM": "thesis is FLAT"}
    assert report.details["forced_exits"] == {}
    proposal = report.proposal
    assert [v.ticker for v in proposal.views] == sorted(opens)
    assert proposal.exits == ()
    assert report.clips == ()  # horizons 21 and 63 are inside the mandate's 21-126
    spy = config.quant.features.sessions_per_year
    for v in proposal.views:
        thesis = theses[v.ticker]
        assert v.exp_return == pytest.approx(
            annualised(thesis.exp_return.p50, thesis.horizon_days, sessions_per_year=spy)
        )
        assert v.confidence == pytest.approx(thesis.conviction * pm.default_trust)
        assert v.horizon_days == thesis.horizon_days
    assert "Opened: AAPL, XOM" in proposal.rationale
    jpm = registry.current("JPM")
    assert jpm is not None
    assert f"[E:{thesis_evidence_id(jpm)}]" not in fake.calls[0].messages[1].content
    check_mandate(pod, view, proposal)


def test_at_the_briefs_original_threshold_only_aapl_opens(lake: Lake, config: AtlasConfig) -> None:
    registry = publish_recorded()
    fake = FakeLLM({AGENT: open_everything})
    pod = build_pod(with_threshold(config, 0.55), fake)
    view = DataView(lake, DAY)
    report = pod.propose_report(PodContext(view, registry=registry))
    assert report.details["pm_status"] == "ok"
    assert [v.ticker for v in report.proposal.views] == ["AAPL"]  # exactly at 0.55
    assert report.details["ineligible"] == {
        "JPM": "thesis is FLAT",
        "XOM": "conviction 0.45 below the open threshold 0.55",
    }
    check_mandate(pod, view, report.proposal)


def test_a_held_book_keeps_aapl_and_exits_the_flat_jpm(lake: Lake, config: AtlasConfig) -> None:
    registry = publish_recorded()
    fake = FakeLLM({AGENT: open_everything})
    pod = build_pod(config, fake, book={"AAPL": 0.03, "JPM": 0.02})
    view = DataView(lake, DAY)
    ctx = PodContext(view, registry=registry, trust={"research_director": 0.8})
    report = pod.propose_report(ctx)
    assert report.details["forced_exits"] == {"JPM": "thesis is FLAT"}
    assert report.details["candidates"] == ["XOM"]
    assert report.proposal.exits == ("JPM",)
    views = {v.ticker: v for v in report.proposal.views}
    assert set(views) == {"AAPL", "XOM"}
    assert views["AAPL"].confidence == pytest.approx(0.55 * 0.8)
    assert views["XOM"].confidence == pytest.approx(0.45 * 0.8)
    check_mandate(pod, view, report.proposal)
