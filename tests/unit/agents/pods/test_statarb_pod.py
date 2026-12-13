"""Stage 39 Task 7: the Stat-Arb pod on the Stage 23 planted-pairs lake (820 sessions to
2024-02-29, three sectors with two planted pairs each, one noise name per sector, one
cross-sector pair, every name an S&P 500 member). The acceptance criterion: proposals are
target weights only and dollar-neutral per pair."""

import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from statarb_world import AS_OF, CAL, LAST, build_pairs_lake, planted_universe

from atlas.agents.pods.base import PodBook, PodContext, proposal_id_for
from atlas.agents.pods.mandate import mandate_violations
from atlas.agents.pods.statarb import PairBook, StatArbPod, book_fingerprint
from atlas.core.audit import AuditLog, EventType
from atlas.core.config import AtlasConfig, PodConfig
from atlas.core.errors import ConfigError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.quant.statarb.backtest import pairs_backtest_from_view

POD = "statarb"
ATLAS = AtlasConfig()
G = ATLAS.pods[POD].statarb.pair_gross if ATLAS.pods[POD].statarb else math.nan


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    out = Lake(tmp_path_factory.mktemp("statarb_pod"))
    build_pairs_lake(out, planted_universe(91, n=820, noise_names=1))
    return out


def _config(atlas: AtlasConfig = ATLAS, **statarb: Any) -> PodConfig:
    base = atlas.pods[POD]
    assert base.statarb is not None
    return base.model_copy(update={"statarb": base.statarb.model_copy(update=statarb)})


def _pod(atlas: AtlasConfig = ATLAS, *, warmup: int = 10, **kwargs: Any) -> StatArbPod:
    return StatArbPod(POD, _config(atlas, warmup_months=warmup), atlas=atlas, **kwargs)


def _view(lake: Lake, day: date, atlas: AtlasConfig = ATLAS) -> DataView:
    return DataView(lake, day, atlas)


def _last_sessions(n: int) -> list[date]:
    """The last `n` sessions up to LAST."""
    return list(CAL.sessions(CAL.offset(LAST, -(n - 1)), LAST))


def _check_pair_neutral(report: Any, pair_gross: float = G) -> None:
    """Each open pair holds +g/2 on its long leg and -g/2 on its short leg; the weights are
    the sum of the pair legs (exact zeros dropped) and net to 0."""
    weights = report.proposal.target_weights
    assert weights is not None and report.proposal.views == ()
    legs: dict[str, float] = {}
    for pair in report.details["pairs"]:
        assert pair["weight_long"] == pair_gross / 2 and pair["weight_short"] == -pair_gross / 2
        assert pair["long"] != pair["short"]
        legs[pair["long"]] = legs.get(pair["long"], 0.0) + pair_gross / 2
        legs[pair["short"]] = legs.get(pair["short"], 0.0) - pair_gross / 2
    assert dict(weights) == {s: w for s, w in legs.items() if w != 0}
    assert math.fsum(weights.values()) == pytest.approx(0.0, abs=1e-15)
    assert report.details["net"] == pytest.approx(0.0, abs=1e-15)


# --- proposals --------------------------------------------------------------------------------


def test_a_daily_run_proposes_dollar_neutral_pairs_on_every_session(lake: Lake) -> None:
    pod = _pod()
    days = _last_sessions(25)
    open_counts = []
    for day in days:
        report = pod.propose_report(PodContext(_view(lake, day)))
        _check_pair_neutral(report)
        assert report.clips == ()
        assert report.proposal.id == proposal_id_for(POD, day)
        weights = dict(report.proposal.target_weights or {})
        held = pod.book_on(day).held
        assert report.proposal.exits == tuple(sorted(held - set(weights)))
        open_counts.append(len(report.details["pairs"]))
        if weights:
            pod.set_book(PodBook(POD, day, weights))
        else:
            pod.set_book(PodBook.empty(POD, day))
    assert max(open_counts) >= 2  # the run holds pairs


def test_the_pod_equals_the_stage23_backtest_at_its_size(lake: Lake) -> None:
    # The pod's open pairs at LAST are those of `pairs_backtest_from_view` over the pod's own
    # replay window, its weights the backtest's targets x pod pair_gross / quant pair_gross.
    pod = _pod()
    report = pod.draft(PodContext(_view(lake, LAST)))
    start = date.fromisoformat(report.details["start"])
    result = pairs_backtest_from_view(_view(lake, AS_OF), start, LAST)
    row = result.backtest.weights.loc[str(LAST)]
    scale = G / ATLAS.quant.statarb.pair_gross
    expected = {s: w * scale for s, w in row.items() if w != 0}
    got = dict(report.proposal.target_weights or {})
    assert got.keys() == expected.keys()
    for s, w in expected.items():
        assert got[s] == pytest.approx(w, rel=1e-12)
    assert len(report.details["pairs"]) == result.daily.loc[str(LAST), "open_pairs"]


def test_held_names_without_a_weight_exit(lake: Lake) -> None:
    pod = _pod(warmup=2, book=PodBook(POD, date(2024, 2, 28), {"ZZZ": 0.01, "ENEN0": -0.01}))
    report = pod.draft(PodContext(_view(lake, LAST)))
    weights = dict(report.proposal.target_weights or {})
    expected = sorted({"ZZZ", "ENEN0"} - set(weights))
    assert list(report.proposal.exits) == expected and "ZZZ" in expected
    assert (
        mandate_violations(
            report.proposal,
            pod.mandate,
            universe=_view(lake, LAST).universe(pod.universe),
            book=pod.book_on(LAST),
        )
        == ()
    )


# --- determinism and state (D7, R6) ---------------------------------------------------------------


def test_two_cold_pods_give_the_same_proposal(lake: Lake) -> None:
    a = _pod(warmup=3).draft(PodContext(_view(lake, LAST)))
    b = _pod(warmup=3).draft(PodContext(_view(lake, LAST)))
    assert a.proposal == b.proposal and a.details == b.details


def test_a_redraft_of_the_same_day_starts_from_the_book_before_it(lake: Lake) -> None:
    pod = _pod(warmup=3)
    days = _last_sessions(3)
    for day in days[:2]:
        pod.draft(PodContext(_view(lake, day)))
    before = pod.pair_book
    first = pod.draft(PodContext(_view(lake, days[2])))
    after = pod.pair_book
    again = pod.draft(PodContext(_view(lake, days[2])))
    assert again.proposal == first.proposal and again.details == first.details
    assert pod.pair_book == after and after != before
    assert after is not None and after.day == days[2]
    assert first.details["replayed"] == 1 and first.details["cold_start"] is False


def test_a_daily_pod_from_its_warm_up_equals_a_cold_pod(lake: Lake) -> None:
    # Started cold in January (replay from March 2023), then advanced day by day; a cold pod
    # at LAST replays from April 2023. Ten months of warm-up make the states the same.
    daily = _pod()
    days = list(CAL.sessions(date(2024, 1, 29), LAST))
    for day in days:
        daily.draft(PodContext(_view(lake, day)))
    cold = _pod()
    report = cold.draft(PodContext(_view(lake, LAST)))
    a, b = daily.pair_book, cold.pair_book
    assert a is not None and b is not None
    assert a.formed == b.formed and a.since_formation == b.since_formation
    assert sorted(a.pairs) == sorted(b.pairs)
    for pid in a.pairs:
        assert a.pairs[pid].state == b.pairs[pid].state
    legs = [(p["pair_id"], p["long"], p["short"]) for p in report.details["pairs"]]
    assert legs and legs == [
        (p["pair_id"], p["long"], p["short"]) for p in daily.diagnostics()["pairs"]
    ]
    assert daily.diagnostics()["weights"] == report.details["weights"]


def test_a_gap_of_sessions_is_replayed(lake: Lake) -> None:
    days = _last_sessions(6)
    daily = _pod(warmup=3)
    for day in days:
        last = daily.draft(PodContext(_view(lake, day)))
    gap = _pod(warmup=3)
    gap.draft(PodContext(_view(lake, days[0])))
    report = gap.draft(PodContext(_view(lake, days[-1])))
    assert report.details["replayed"] == 5 and report.details["cold_start"] is False
    assert gap.pair_book == daily.pair_book
    assert report.proposal.target_weights == last.proposal.target_weights


def test_a_book_far_behind_cold_starts(lake: Lake) -> None:
    pod = _pod(warmup=2)
    pod.draft(PodContext(_view(lake, date(2023, 9, 5))))
    report = pod.draft(PodContext(_view(lake, LAST)))
    assert report.details["cold_start"] is True
    assert report.details["start"] == CAL.sessions(date(2023, 12, 1), LAST)[0].isoformat()
    fresh = _pod(warmup=2).draft(PodContext(_view(lake, LAST)))
    assert report.proposal == fresh.proposal


def test_a_pair_book_dated_after_the_day_is_refused(lake: Lake) -> None:
    pod = _pod(warmup=2)
    days = _last_sessions(3)
    pod.draft(PodContext(_view(lake, days[-1])))
    with pytest.raises(ValueError, match="after"):
        pod.draft(PodContext(_view(lake, days[0])))


def test_a_given_pair_book_is_continued_and_checked(lake: Lake) -> None:
    days = _last_sessions(2)
    first = _pod(warmup=2)
    first.draft(PodContext(_view(lake, days[0])))
    saved = PairBook.from_dict(json.loads(json.dumps(first.pair_book.to_dict())))  # type: ignore[union-attr]
    restored = _pod(warmup=2, pair_book=saved)
    a = first.draft(PodContext(_view(lake, days[1])))
    b = restored.draft(PodContext(_view(lake, days[1])))
    assert a.proposal == b.proposal
    other = ATLAS.quant.statarb.model_copy(update={"entry_z": 2.5})
    foreign = PairBook.empty(book_fingerprint(other))
    with pytest.raises(ConfigError, match="other settings"):
        _pod(pair_book=foreign)
    with pytest.raises(ConfigError, match="other settings"):
        _pod().set_pair_book(foreign)


# --- guards (R8, R10) -----------------------------------------------------------------------------


def _with_mandate(**mandate: Any) -> PodConfig:
    base = _config()
    return base.model_copy(update={"mandate": base.mandate.model_copy(update=mandate)})


@pytest.mark.parametrize(
    ("update", "match"),
    [
        ({"long_allowed": False}, "both sides"),
        ({"short_allowed": False}, "both sides"),
        ({"max_names": 79}, "max_names"),
        ({"max_gross": 0.29}, "max_gross"),
    ],
)
def test_a_mandate_that_could_break_pair_neutrality_is_refused(
    update: dict[str, Any], match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        StatArbPod(POD, _with_mandate(**update), atlas=ATLAS)


def test_the_mandate_bound_itself_is_accepted() -> None:
    StatArbPod(POD, _with_mandate(max_names=80, max_gross=0.30), atlas=ATLAS)


def test_missing_section_and_universe_mismatch_are_refused() -> None:
    with pytest.raises(ConfigError, match="statarb"):
        StatArbPod(POD, ATLAS.pods[POD].model_copy(update={"statarb": None}), atlas=ATLAS)
    with pytest.raises(ConfigError, match="universe"):
        StatArbPod(POD, _config().model_copy(update={"universe": "macro_etfs"}), atlas=ATLAS)


def test_a_view_with_other_statarb_settings_is_refused(lake: Lake) -> None:
    other = ATLAS.model_copy(
        update={
            "quant": ATLAS.quant.model_copy(
                update={"statarb": ATLAS.quant.statarb.model_copy(update={"entry_z": 2.5})}
            )
        }
    )
    pod = _pod()
    with pytest.raises(ConfigError, match="settings"):
        pod.draft(PodContext(_view(lake, LAST, other)))
    assert pod.pair_book is None


# --- diagnostics, details, audit ------------------------------------------------------------------


def test_diagnostics_and_details(lake: Lake) -> None:
    pod = _pod(warmup=3)
    assert pod.diagnostics() == {}
    report = pod.draft(PodContext(_view(lake, LAST)))
    details = report.details
    json.dumps(dict(details), allow_nan=False)
    assert pod.diagnostics() == details
    pod.diagnostics()["pairs"].clear()  # a copy
    assert pod.diagnostics() == details
    book = pod.pair_book
    assert book is not None
    assert details["day"] == LAST.isoformat()
    assert details["formed"] == book.formed.isoformat()  # type: ignore[union-attr]
    assert details["since_formation"] == book.since_formation
    assert details["selected"] == len(book.pairs)
    assert [p["pair_id"] for p in details["pairs"]] == list(book.open_pairs)
    assert details["pair_gross"] == G
    assert details["gross"] == pytest.approx(
        sum(abs(w) for w in (report.proposal.target_weights or {}).values())
    )
    assert details["names"] == len(report.proposal.target_weights or {})
    for pair in details["pairs"]:
        assert set(pair) >= {
            "pair_id",
            "sector",
            "long",
            "short",
            "state",
            "held",
            "z",
            "exp_return",
            "confidence",
            "pvalue",
            "hedge_ratio",
            "half_life",
            "weight_long",
            "weight_short",
        }
    assert isinstance(details["events"], list)
    assert details["cold_start"] is True and details["replayed"] > 40
    assert "pairs" in report.proposal.rationale


def test_propose_records_one_audit_event(lake: Lake, tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    with run_context(as_of=LAST) as run:
        pod = _pod(warmup=2, audit=AuditLog(path))
        report = pod.propose_report(PodContext(_view(lake, LAST)))
    (event,) = [json.loads(line) for line in path.read_text().splitlines()]
    assert event["event_type"] == EventType.PROPOSAL and event["actor"] == POD
    assert event["run_id"] == run.run_id
    assert event["payload"]["proposal"]["target_weights"] == dict(
        report.proposal.target_weights or {}
    )
    assert event["payload"]["details"] == json.loads(json.dumps(dict(report.details)))
    assert AuditLog.verify_chain(path)


# --- from the audit (Task 10) ---------------------------------------------------------------------


def test_set_pair_book_continues_from_the_book(lake: Lake) -> None:
    days = _last_sessions(2)
    first = _pod(warmup=2)
    first.draft(PodContext(_view(lake, days[0])))
    saved = PairBook.from_dict(first.pair_book.to_dict())  # type: ignore[union-attr]
    later = _pod(warmup=2)
    later.set_pair_book(saved)
    assert later.pair_book is saved
    a = first.draft(PodContext(_view(lake, days[1])))
    b = later.draft(PodContext(_view(lake, days[1])))
    assert a.proposal == b.proposal and b.details["replayed"] == 1
    assert b.details["cold_start"] is False


def test_a_restored_book_of_the_day_itself_cold_starts(lake: Lake) -> None:
    # The book before the day is not known, so a draft on the restored book's own day starts
    # cold (deterministic, equal to a fresh pod) instead of advancing the day twice.
    day = LAST
    first = _pod(warmup=2)
    first.draft(PodContext(_view(lake, day)))
    restored = _pod(warmup=2, pair_book=first.pair_book)
    report = restored.draft(PodContext(_view(lake, day)))
    fresh = _pod(warmup=2).draft(PodContext(_view(lake, day)))
    assert report.details["cold_start"] is True
    assert report.proposal == fresh.proposal


def test_a_universe_without_members_proposes_nothing(tmp_path: Path) -> None:
    # Every name left the index before the replayed window: no names, no pairs, every held
    # name exits.
    lake = Lake(tmp_path / "ended")
    build_pairs_lake(lake, planted_universe(91, n=820, noise_names=1), end_date=date(2023, 6, 30))
    view = _view(lake, LAST)
    assert view.members_on(LAST, "sp500") == []
    pod = _pod(warmup=1, book=PodBook(POD, LAST, {"AAA": 0.01}))
    report = pod.draft(PodContext(view))
    assert report.proposal.target_weights == {}
    assert report.proposal.exits == ("AAA",)
    assert report.details["selected"] == 0 and report.details["pairs"] == []
    assert report.details["names"] == 0 and report.details["replayed"] > 1
