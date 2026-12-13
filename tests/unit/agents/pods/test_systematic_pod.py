"""Stage 39 Task 5: the Systematic Factor pod on the Stage 22 equity world (12 names in three
sectors plus one without a sector, bars to 2024-02-29, decisions read at 2024-03-01).

Quotas in this world: Information Technology 4 names, Financials 4, Health Care 3 and one
name without a sector, so at most 2 / 2 / 1 / 0 names per side."""

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from alpha_world import CAL, EQUITY_AS_OF, build_equity_world, equity_config
from factor_world import FactorWorld

from atlas.agents.pods.base import PodBook, PodContext, proposal_id_for
from atlas.agents.pods.mandate import mandate_violations
from atlas.agents.pods.systematic import (
    ExitReason,
    SignalJournal,
    SystematicFactorPod,
    journal_fingerprint,
    journal_ic_history,
    select_book,
)
from atlas.core.audit import AuditLog, EventType
from atlas.core.config import AtlasConfig, PodConfig
from atlas.core.errors import ConfigError, LookAheadError
from atlas.core.pit import tag_label
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.quant.alpha.calibration import trailing_ic
from atlas.quant.alpha.multifactor import COMPOSITE, MultiFactorModel, component_frame

POD = "systematic"


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> FactorWorld:
    return build_equity_world(Lake(tmp_path_factory.mktemp("systematic_pod")))


def _atlas(**multifactor: object) -> AtlasConfig:
    base = equity_config(**multifactor)
    return base.model_copy(
        update={
            "quant": base.quant.model_copy(
                update={"research": base.quant.research.model_copy(update={"min_names": 5})}
            )
        }
    )


def _pod_config(atlas: AtlasConfig, **update: Any) -> PodConfig:
    return atlas.pods[POD].model_copy(update=update)


def _pod(atlas: AtlasConfig, **kwargs: Any) -> SystematicFactorPod:
    return SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas, **kwargs)


def _view(world: FactorWorld, atlas: AtlasConfig, day: date = EQUITY_AS_OF) -> DataView:
    return DataView(world.lake, day, atlas)


def _mondays(start: date, end: date) -> list[date]:
    """The first session of each ISO week from `start` to `end`."""
    out: list[date] = []
    for day in CAL.sessions(start, end):
        if not out or day.isocalendar()[:2] != out[-1].isocalendar()[:2]:
            out.append(day)
    return out


def _book_of(pod: str, day: date, longs: tuple[str, ...], shorts: tuple[str, ...]) -> PodBook:
    weights = {s: 0.01 for s in longs} | {s: -0.01 for s in shorts}
    return PodBook(pod, day, weights)


# --- views ----------------------------------------------------------------------------------------


def test_views_are_the_stage22_frame_of_the_selected_names(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    pod = _pod(atlas)
    report = pod.draft(PodContext(view))
    frame = MultiFactorModel(config=atlas.quant.alpha.multifactor).predict(view)
    panel = component_frame(view)
    selection = select_book(
        frame, panel.sectors, PodBook.empty(POD, view.day), atlas.pods[POD].systematic
    )
    proposal = report.proposal
    assert proposal.id == proposal_id_for(POD, EQUITY_AS_OF)
    assert proposal.pod == POD and proposal.as_of == EQUITY_AS_OF
    assert proposal.target_weights is None and proposal.exits == ()
    assert [v.ticker for v in proposal.views] == list(selection.longs + selection.shorts)
    assert selection.longs and selection.shorts
    for v in proposal.views:
        assert v.exp_return == pytest.approx(frame.at[v.ticker, "exp_return_ann"], rel=1e-12)
        assert v.confidence == pytest.approx(frame.at[v.ticker, "confidence"], rel=1e-12)
        assert v.horizon_days == 21
    assert all(v.exp_return > 0 for v in proposal.views if v.ticker in selection.longs)
    assert all(v.exp_return < 0 for v in proposal.views if v.ticker in selection.shorts)
    # Sector quotas of this world: at most 2 / 2 / 1 names per side, none without a sector.
    assert len(selection.longs) <= 5 and len(selection.shorts) <= 5
    assert "LLL" not in selection.longs + selection.shorts


def test_the_draft_is_inside_the_mandate(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    pod = _pod(atlas)
    draft = pod.draft(PodContext(view))
    assert (
        mandate_violations(
            draft.proposal,
            pod.mandate,
            universe=view.universe(pod.universe),
            book=pod.book_on(view.day),
        )
        == ()
    )
    report = _pod(atlas).propose_report(PodContext(view))
    assert report.clips == ()
    assert report.proposal == draft.proposal


# --- determinism (D7) -----------------------------------------------------------------------------


def test_same_input_gives_the_same_proposal(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    first, second = _pod(atlas), _pod(atlas)
    a = first.draft(PodContext(view))
    b = second.draft(PodContext(_view(world, atlas)))
    assert a.proposal == b.proposal
    assert a.details == b.details
    assert first.diagnostics() == second.diagnostics()
    journal = first.journal.to_dict()
    again = first.draft(PodContext(view))
    assert again.proposal == a.proposal and again.details == a.details
    assert first.journal.to_dict() == journal
    assert first.journal.days == (EQUITY_AS_OF,)


# Ranks at 2024-03-01 (score, best first): Financials FFF EEE | GGG HHH (negative edge);
# Information Technology AAA | CCC BBB DDD (negative); Health Care KKK III | JJJ (negative);
# LLL has no sector. Quotas 2 / 2 / 1 per side, band = quota + ceil(0.5 x quota) = 3 / 3 / 2.


def test_held_names_not_selected_exit_with_their_reason(world: FactorWorld) -> None:
    atlas = _atlas()
    book = PodBook(POD, date(2024, 2, 26), {"ZZZ": 0.01, "CCC": 0.01, "HHH": 0.01})
    report = _pod(atlas, book=book).draft(PodContext(_view(world, atlas)))
    # ZZZ is not scored; CCC lost its long edge and is third short in its sector (quota 2);
    # HHH flips to a short view: an entry on the other side, not an exit.
    assert report.proposal.exits == ("CCC", "ZZZ")
    assert report.details["exits"] == {
        "CCC": ExitReason.NO_EDGE.value,
        "ZZZ": ExitReason.NOT_SCORED.value,
    }
    assert "HHH" in report.details["shorts"] and "HHH" in report.details["entered"]
    hhh = next(v for v in report.proposal.views if v.ticker == "HHH")
    assert hhh.exp_return < 0


def test_the_hold_band_keeps_a_held_name_that_a_cold_pod_would_not_pick(
    world: FactorWorld,
) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    cold = _pod(atlas).draft(PodContext(view))
    assert "KKK" in cold.details["longs"] and "III" not in cold.details["longs"]
    book = PodBook(POD, date(2024, 2, 26), {"III": 0.01})
    report = _pod(atlas, book=book).draft(PodContext(view))
    # III is second long in Health Care (quota 1, band 2) with a positive edge: kept, and
    # it holds the sector's only long slot, so KKK does not enter.
    assert "III" in report.details["kept"] and "III" in report.details["longs"]
    assert "KKK" not in report.details["longs"]
    assert report.proposal.exits == ()


def test_without_a_band_the_same_name_exits_out_of_band(world: FactorWorld) -> None:
    atlas = _atlas()
    settings = atlas.pods[POD].systematic
    assert settings is not None
    config = _pod_config(atlas, systematic=settings.model_copy(update={"hold_band": 0.0}))
    book = PodBook(POD, date(2024, 2, 26), {"III": 0.01})
    pod = SystematicFactorPod(POD, config, atlas=atlas, book=book)
    report = pod.draft(PodContext(_view(world, atlas)))
    assert report.details["exits"] == {"III": ExitReason.OUT_OF_BAND.value}
    assert "KKK" in report.details["longs"]


# --- the journal and the trailing IC (R1) ---------------------------------------------------------


def _weekly_run(world: FactorWorld, atlas: AtlasConfig) -> tuple[SystematicFactorPod, list[Any]]:
    """Weekly drafts from 2023-10-02 to 2024-03-01, the book following each proposal."""
    pod = _pod(atlas)
    reports = []
    for day in [*_mondays(date(2023, 10, 2), date(2024, 2, 26)), EQUITY_AS_OF]:
        report = pod.draft(PodContext(_view(world, atlas, day)))
        reports.append(report)
        details = report.details
        pod.set_book(_book_of(POD, day, tuple(details["longs"]), tuple(details["shorts"])))
    return pod, reports


def test_confidence_comes_from_the_journal_once_enough_ics_are_known(world: FactorWorld) -> None:
    atlas = _atlas(ic_min_obs=3)
    cfg = atlas.quant.alpha.multifactor
    pod = _pod(atlas)
    days = [*_mondays(date(2023, 10, 2), date(2024, 2, 26)), EQUITY_AS_OF]
    sources = []
    for i, day in enumerate(days):
        view = _view(world, atlas, day)
        before = pod.journal
        report = pod.draft(PodContext(view))
        sources.append(report.details["ic"]["source"])
        if i in (0, len(days) - 1):
            ic = journal_ic_history(before, view, cfg.horizon, min_names=5)
            model = MultiFactorModel(config=cfg, ic_history=None if ic.empty else ic)
            frame = model.predict(view)
            by_ticker = {v.ticker: v for v in report.proposal.views}
            assert by_ticker  # the composite's journal IC is positive in this world
            for ticker, v in by_ticker.items():
                assert v.exp_return == pytest.approx(frame.at[ticker, "exp_return_ann"], rel=1e-12)
                assert v.confidence == pytest.approx(frame.at[ticker, "confidence"], rel=1e-12)
        pod.set_book(
            _book_of(POD, day, tuple(report.details["longs"]), tuple(report.details["shorts"]))
        )
    assert sources[0] == "prior"
    assert sources[-1] == "history"
    last = pod.diagnostics()
    assert last["ic"]["journal_obs"] >= 3 and last["ic"]["seed_obs"] == 0
    assert last["ic"]["n_obs"] == last["ic"]["journal_obs"]
    assert last["ic"]["mean"] > 0 and 0 < last["ic"]["reliability"] <= 1
    assert last["ic"]["used"] == last["ic"]["mean"]
    assert last["weight_source"] == "fixed"
    prior = atlas.quant.alpha.multifactor.prior_confidence
    assert all(v.confidence != pytest.approx(prior) for v in report.proposal.views)
    # The journal keeps the window only and holds the composite of every decision.
    assert pod.journal.days == tuple(days)
    assert all(COMPOSITE in f.columns for f in pod.journal.entries.values())


def test_a_negative_journal_ic_switches_the_signal_off(world: FactorWorld) -> None:
    # With IC weighting the composite's journal IC is negative in this world: the Grinold IC
    # is floored at 0, every expected return is 0 and the held names all exit (R4).
    atlas = _atlas(ic_min_obs=3, weighting="ic")
    _, reports = _weekly_run(world, atlas)
    first, last = reports[0].details, reports[-1].details
    assert first["signal"] == "on" and first["weight_source"] == "fixed"
    assert last["signal"] == "off" and last["ic"]["source"] == "history"
    assert last["ic"]["mean"] < 0 and last["ic"]["used"] == 0.0
    assert last["ic"]["reliability"] == 0.0
    assert last["weight_source"] == "ic"
    assert reports[-1].proposal.views == ()
    held = reports[-2].details["longs"] + reports[-2].details["shorts"]
    assert held and sorted(reports[-1].proposal.exits) == sorted(held)
    assert set(last["exits"].values()) == {ExitReason.NO_EDGE.value}


def test_the_journal_records_the_cleaned_components_and_composite(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    pod = _pod(atlas)
    pod.draft(PodContext(view))
    entry = pod.journal.entries[EQUITY_AS_OF]
    panel = component_frame(view)
    frame = MultiFactorModel(config=atlas.quant.alpha.multifactor).predict(view)
    expected = panel.values.sort_index()
    pd.testing.assert_frame_equal(
        entry.drop(columns=COMPOSITE),
        expected,
        check_names=False,
        check_index_type=False,
        check_column_type=False,
    )
    got = entry[COMPOSITE].reindex(frame.index)
    np.testing.assert_allclose(got.to_numpy(), frame["score"].to_numpy(), rtol=1e-12)


def test_a_seed_with_a_negative_ic_switches_the_signal_off(world: FactorWorld) -> None:
    atlas = _atlas(ic_min_obs=3)
    sessions = CAL.sessions(date(2023, 6, 1), date(2023, 12, 29))
    seed = pd.DataFrame(
        {COMPOSITE: -0.05 + 0.01 * np.sin(np.arange(len(sessions)))},
        index=pd.DatetimeIndex(pd.to_datetime(sessions), name="date"),
    )
    book = PodBook(POD, date(2024, 2, 26), {"AAA": 0.01, "HHH": -0.01})
    pod = _pod(atlas, ic_seed=seed, book=book)
    report = pod.draft(PodContext(_view(world, atlas)))
    assert report.proposal.views == ()
    assert report.proposal.exits == ("AAA", "HHH")
    assert report.details["signal"] == "off"
    assert report.details["ic"]["source"] == "history"
    assert report.details["ic"]["used"] == 0.0
    assert report.details["ic"]["seed_obs"] == len(sessions)
    assert set(report.details["exits"].values()) == {ExitReason.NO_EDGE.value}
    assert "signal off" in report.proposal.rationale


def test_a_seed_with_a_positive_ic_is_used_before_the_journal_has_any(world: FactorWorld) -> None:
    atlas = _atlas(ic_min_obs=3)
    sessions = CAL.sessions(date(2023, 6, 1), date(2023, 12, 29))
    seed = pd.DataFrame(
        {COMPOSITE: 0.04 + 0.02 * np.sin(np.arange(len(sessions)))},
        index=pd.DatetimeIndex(pd.to_datetime(sessions), name="date"),
    )
    view = _view(world, atlas)
    report = _pod(atlas, ic_seed=seed).draft(PodContext(view))
    frame = MultiFactorModel(config=atlas.quant.alpha.multifactor, ic_history=seed).predict(view)
    assert report.details["ic"]["source"] == "history"
    assert report.details["signal"] == "on"
    for v in report.proposal.views:
        assert v.confidence == pytest.approx(frame.at[v.ticker, "confidence"], rel=1e-12)
        assert v.exp_return == pytest.approx(frame.at[v.ticker, "exp_return_ann"], rel=1e-12)


def test_a_labelled_seed_is_refused(world: FactorWorld) -> None:
    atlas = _atlas()
    seed = tag_label(pd.DataFrame({COMPOSITE: [0.05]}, index=pd.to_datetime(["2023-06-01"])))
    pod = _pod(atlas, ic_seed=seed)
    with pytest.raises(LookAheadError):
        pod.draft(PodContext(_view(world, atlas)))


# --- refusals -------------------------------------------------------------------------------------


def test_a_pod_without_systematic_settings_is_refused() -> None:
    atlas = _atlas()
    with pytest.raises(ConfigError, match="systematic"):
        SystematicFactorPod(POD, _pod_config(atlas, systematic=None), atlas=atlas)


def test_a_universe_other_than_the_models_is_refused() -> None:
    atlas = _atlas()
    with pytest.raises(ConfigError, match="universe"):
        SystematicFactorPod(POD, _pod_config(atlas, universe="macro_etfs"), atlas=atlas)


def test_a_view_with_other_settings_is_refused(world: FactorWorld) -> None:
    pod = _pod(_atlas())
    other = _atlas(min_coverage=0.8)
    with pytest.raises(ConfigError, match="settings"):
        pod.draft(PodContext(_view(world, other)))
    assert pod.journal.days == ()


def test_a_journal_from_other_settings_is_refused() -> None:
    atlas = _atlas()
    foreign = SignalJournal.empty(journal_fingerprint(_atlas(min_coverage=0.8)))
    with pytest.raises(ConfigError, match="other settings"):
        _pod(atlas, journal=foreign)
    pod = _pod(atlas)
    with pytest.raises(ConfigError, match="other settings"):
        pod.set_journal(foreign)
    own = SignalJournal.empty(journal_fingerprint(atlas))
    pod.set_journal(own)
    assert pod.journal is own


def test_a_book_dated_after_the_day_is_refused(world: FactorWorld) -> None:
    atlas = _atlas()
    pod = _pod(atlas, book=PodBook(POD, EQUITY_AS_OF + timedelta(days=3), {"AAA": 0.01}))
    with pytest.raises(ValueError, match="after"):
        pod.draft(PodContext(_view(world, atlas)))


# --- diagnostics, details, audit (D8) -------------------------------------------------------------


def test_diagnostics_and_details_are_json_signal_stats(world: FactorWorld) -> None:
    atlas = _atlas()
    pod = _pod(atlas)
    assert pod.diagnostics() == {}
    report = pod.draft(PodContext(_view(world, atlas)))
    details = report.details
    json.dumps(dict(details), allow_nan=False)
    assert pod.diagnostics() == details
    with pytest.raises(TypeError):
        pod.diagnostics()["signal"] = "x"  # type: ignore[index]
    pod.diagnostics()["ic"]["used"] = 9.0  # a copy: the pod's stats do not change
    assert pod.diagnostics() == details
    assert details["signal"] == "on"
    assert details["scored"] == 12
    ic = details["ic"]
    assert ic["source"] == "prior"
    assert ic["used"] == atlas.quant.alpha.multifactor.ic_prior
    assert ic["reliability"] == atlas.quant.alpha.multifactor.prior_confidence
    assert ic["mean"] is None and ic["t_stat"] is None and ic["n_obs"] == 0
    assert ic["journal_obs"] == 0 and ic["seed_obs"] == 0
    assert details["weight_source"] == "fixed"
    assert set(details["weights"]) == set(atlas.quant.alpha.multifactor.components)
    assert set(details["quotas"]) == {
        "Financials",
        "Health Care",
        "Information Technology",
        "unknown",
    }
    assert details["quotas"]["unknown"] == [0, 0]
    assert details["traded"] == len(details["longs"]) + len(details["shorts"])
    assert sorted(details["entered"]) == sorted(details["longs"] + details["shorts"])
    assert details["kept"] == [] and details["exits"] == {}
    assert details["journal_days"] == 1
    assert details["horizon_days"] == 21
    assert "long" in report.proposal.rationale and "short" in report.proposal.rationale


def test_propose_records_one_audit_event_with_the_details(
    world: FactorWorld, tmp_path: Path
) -> None:
    atlas = _atlas()
    path = tmp_path / "audit.jsonl"
    with run_context(as_of=EQUITY_AS_OF) as run:
        pod = _pod(atlas, audit=AuditLog(path))
        report = pod.propose_report(PodContext(_view(world, atlas), run_id=run.run_id))
    (event,) = [json.loads(line) for line in path.read_text().splitlines()]
    assert event["event_type"] == EventType.PROPOSAL
    assert event["actor"] == POD and event["run_id"] == run.run_id
    assert event["payload"]["proposal"]["id"] == report.proposal.id
    assert event["payload"]["details"] == json.loads(json.dumps(dict(report.details)))
    assert AuditLog.verify_chain(path)


# --- from the audit (Task 10) ---------------------------------------------------------------------


def test_a_seed_without_the_composite_leaves_the_prior(world: FactorWorld) -> None:
    # An IC history of components only says nothing about the composite: the prior applies.
    atlas = _atlas(ic_min_obs=3)
    sessions = CAL.sessions(date(2023, 6, 1), date(2023, 12, 29))
    seed = pd.DataFrame(
        {"quality": 0.05 + 0.01 * np.sin(np.arange(len(sessions)))},
        index=pd.DatetimeIndex(pd.to_datetime(sessions), name="date"),
    )
    view = _view(world, atlas)
    report = _pod(atlas, ic_seed=seed).draft(PodContext(view))
    cfg = atlas.quant.alpha.multifactor
    assert report.details["ic"]["source"] == "prior"
    assert report.details["ic"]["used"] == cfg.ic_prior
    assert report.details["ic"]["reliability"] == cfg.prior_confidence
    assert report.details["ic"]["n_obs"] == 0


def test_a_universe_without_members_records_nothing(tmp_path: Path) -> None:
    # Every name left the index before the decision: nothing is scored, every held name
    # exits `not_scored`, and the journal records no entry for the day.
    lake = Lake(tmp_path / "ended")
    world = build_equity_world(lake)
    members = lake.read_table("index_membership")
    ended = members.assign(end_date=date(2023, 6, 30))
    lake.write_table("index_membership", ended, mode="upsert")
    atlas = _atlas()
    view = _view(world, atlas)
    assert view.universe("sp500") == []
    pod = _pod(atlas, book=PodBook(POD, date(2024, 2, 26), {"AAA": 0.01}))
    report = pod.draft(PodContext(view))
    assert report.proposal.views == ()
    assert report.proposal.exits == ("AAA",)
    assert report.details["scored"] == 0 and report.details["signal"] == "off"
    assert report.details["exits"] == {"AAA": ExitReason.NOT_SCORED.value}
    assert pod.journal.days == () and report.details["journal_days"] == 0


def test_a_seed_is_used_only_before_the_journal_starts(world: FactorWorld) -> None:
    # A8: a seed overlapping the journal's period must not be counted next to the journal.
    atlas = _atlas(ic_min_obs=3)
    cfg = atlas.quant.alpha.multifactor
    sessions = CAL.sessions(date(2023, 6, 1), date(2024, 2, 23))
    seed = pd.DataFrame(
        {COMPOSITE: 0.04 + 0.02 * np.sin(np.arange(len(sessions)))},
        index=pd.DatetimeIndex(pd.to_datetime(sessions), name="date"),
    )
    pod = _pod(atlas, ic_seed=seed)
    days = [*_mondays(date(2023, 11, 6), date(2024, 2, 26)), EQUITY_AS_OF]
    for day in days:
        view = _view(world, atlas, day)
        before = pod.journal
        report = pod.draft(PodContext(view))
    start = pd.Timestamp(days[0])
    own = journal_ic_history(before, view, cfg.horizon, min_names=5)
    expected = trailing_ic(
        pd.concat([seed.loc[seed.index < start], own]).sort_index(),
        view.day,
        cfg.horizon,
        window_months=cfg.ic_window_months,
        min_obs=cfg.ic_min_obs,
        calendar=CAL,
    ).loc[COMPOSITE]
    ic = report.details["ic"]
    assert ic["journal_obs"] >= 3
    assert ic["n_obs"] == expected["n_obs"]
    assert ic["mean"] == pytest.approx(expected["mean"], rel=1e-12)
    assert ic["seed_obs"] == int((seed.index < start).sum())
