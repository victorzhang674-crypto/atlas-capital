"""Stage 39 Task 10 (mutation testing): Stat-Arb behaviour the first mutmut run showed was
not pinned. The pair book's serialised format (a restored book must keep the formation day,
the pending `params_next`, the lock and NaN fields), the event fields, the breakdown and
p-value boundaries, the z window's first row, the lock rule with pending parameters, the
cold-start boundary and its log, the configured universe, and the report's texts.

The engine tests use a hand-made panel (`_panel`): `AAA` carries the spread, `BBB` is flat
at 0, every session is in January 2024, and the book's day is the session before `DAY`, so
no formation and no p-value re-test happen."""

import dataclasses
import hashlib
import json
import math
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from statarb_world import CAL, LAST, build_pairs_lake, planted_universe
from structlog.testing import capture_logs

import atlas.agents.pods.statarb as statarb_module
from atlas.agents.pods.base import PodContext
from atlas.agents.pods.mandate import GROSS_TOLERANCE
from atlas.agents.pods.statarb import (
    LivePair,
    PairBook,
    PairEvent,
    PairEventKind,
    StatArbPod,
    _no_data,
    _Panel,
    _test_pvalue,
    advance,
    book_fingerprint,
)
from atlas.core.config import AtlasConfig, PodConfig, StatArbConfig
from atlas.core.errors import ConfigError, DataError, LookAheadError
from atlas.core.pit import tag_label
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.quant.statarb.selection import Pair, coint_pvalue, log_price_panel, pair_id
from atlas.quant.statarb.signals import PairState, SpreadState, latest_zscore

CFG = StatArbConfig()
FP = book_fingerprint(CFG)
PERIODS = 252
SESSIONS = [d.date() for d in pd.bdate_range("2024-01-02", periods=11)]  # all in January
DAY = SESSIONS[10]  # k = 10 rows before it
PID = pair_id("AAA", "BBB")
# half-life 5 -> z window n = max(round(2.0 x 5), 5) = 10 = k: the window starts at row 0.
P = Pair(PID, "AAA", "BBB", "Tech", 1.0, 0.0, 5.0, 0.3, 0.01, 0.9, date(2024, 1, 2))
P2 = dataclasses.replace(P, hedge_ratio=1.1, formed=date(2024, 1, 16))
SECTORS = pd.Series({"AAA": "Tech", "BBB": "Tech"})
QUIET = [0.0, 0.01, -0.01, 0.01, -0.01, 0.01, -0.01, 0.01, -0.01, 0.0]  # z ~ 0
JUMP = [0.0, 0.001, -0.001, 0.0, 0.001, -0.001, 0.0, 0.001, -0.001, 0.1]  # z ~ +2.8

POD = "statarb"
ATLAS = AtlasConfig()


def _panel(window: list[float]) -> pd.DataFrame:
    """Log prices for `SESSIONS`: `AAA` = the spread `window` then a last row, `BBB` = 0."""
    aaa = [*window, 0.0]
    index = pd.DatetimeIndex(pd.to_datetime(SESSIONS), name="date")
    return pd.DataFrame({"AAA": aaa, "BBB": [0.0] * len(aaa)}, index=index)


def _book(live: LivePair) -> PairBook:
    return PairBook(FP, day=SESSIONS[9], formed=SESSIONS[0], since_formation=0, pairs={PID: live})


def _step(live: LivePair, window: list[float], members: tuple[str, ...] = ("AAA", "BBB")) -> Any:
    return advance(
        _book(live),
        DAY,
        _panel(window),
        members=members,
        sectors=SECTORS,
        config=CFG,
        periods=PERIODS,
    )


def _z(window: list[float]) -> float:
    return latest_zscore(np.asarray(window), 10)[0]


# --- the engine: events, boundaries, the z window -------------------------------------------------


def test_an_entry_on_the_z_window_s_first_row_is_an_event_with_its_fields() -> None:
    adv = _step(LivePair(P), JUMP)
    z = _z(JUMP)
    assert CFG.entry_z < z <= CFG.stop_z
    assert adv.formed is False and adv.selected == ()
    assert adv.book.since_formation == 1  # one session after the book's
    assert adv.events == (PairEvent(PID, PairEventKind.ENTER_SHORT, False, z),)
    assert adv.events[0].closed is False
    assert adv.events[0].as_dict() == {
        "pair_id": PID,
        "kind": "enter_short",
        "closed": False,
        "z": z,
    }
    assert adv.book.pairs[PID].state == PairState(SpreadState.SHORT)


def test_an_exit_closes_the_open_pair() -> None:
    live = LivePair(P, PairState(SpreadState.SHORT, 3), pvalue=0.01)
    adv = _step(live, QUIET)
    z = _z(QUIET)
    assert abs(z) < CFG.exit_z
    assert adv.events == (PairEvent(PID, PairEventKind.EXIT, True, z),)
    assert adv.events[0].closed is True


def test_a_flat_pair_breaking_down_locks_without_closing_anything() -> None:
    adv = _step(LivePair(P, PairState(), pvalue=0.5), QUIET)
    assert adv.events == (PairEvent(PID, PairEventKind.BREAKDOWN, False, _z(QUIET)),)
    assert adv.book.pairs[PID].state == PairState(locked=True)


def test_a_pvalue_at_the_breakdown_bound_is_not_a_breakdown() -> None:
    adv = _step(LivePair(P, PairState(), pvalue=CFG.breakdown_pvalue), QUIET)
    assert adv.events == ()
    assert adv.book.pairs[PID].state == PairState()


def test_a_lock_switches_to_the_pending_parameters_and_keeps_the_pvalue() -> None:
    live = LivePair(P, PairState(SpreadState.LONG, 2), pvalue=0.01, params_next=P2)
    adv = _step(live, QUIET, members=("AAA",))
    assert adv.events == (PairEvent(PID, PairEventKind.LEFT_UNIVERSE, True, None),)
    assert adv.book.pairs[PID] == LivePair(P2, PairState(locked=True), 0.01)


def test_the_panel_is_read_as_floats() -> None:
    live = LivePair(P)
    as_float = _step(live, JUMP)
    as_object = advance(
        _book(live),
        DAY,
        _panel(JUMP).astype(object),
        members=("AAA", "BBB"),
        sectors=SECTORS,
        config=CFG,
        periods=PERIODS,
    )
    assert as_object == as_float


def test_log_prices_that_are_a_label_or_unordered_are_refused() -> None:
    with pytest.raises(LookAheadError, match="the log prices is a forward-return label"):
        _Panel.of(tag_label(_panel(QUIET)))
    with pytest.raises(ValueError, match=r"^log prices must have unique, ascending session dates$"):
        _Panel.of(_panel(QUIET).iloc[::-1])


def test_no_data_looks_at_the_z_window_only() -> None:
    frame = pd.DataFrame(
        {"AAA": [math.nan, *([0.0] * 19)], "BBB": [0.0] * 20},
        index=pd.DatetimeIndex(pd.bdate_range("2024-01-02", periods=20), name="date"),
    )
    panel = _Panel.of(frame)
    assert _no_data(panel, P, 20, 5) is False  # the gap is before rows 15-19
    assert _no_data(panel, P, 3, 5) is True  # rows 0-2: the window starts at row 0
    clean = _Panel.of(frame.fillna(0.0))
    assert _no_data(clean, P, 0, 5) is True  # no row before the first session
    assert _no_data(clean, P, 1, 5) is False


def test_the_retest_runs_on_exactly_formation_rows_and_needs_both_legs() -> None:
    rng = np.random.default_rng(39)
    x = np.cumsum(rng.normal(0.0, 0.01, 60))
    y = x + rng.normal(0.0, 0.002, 60)
    frame = pd.DataFrame(
        {"AAA": y, "BBB": x},
        index=pd.DatetimeIndex(pd.bdate_range("2023-01-02", periods=60), name="date"),
    )
    panel = _Panel.of(frame)
    got = _test_pvalue(panel, P, 60, 60)
    assert got == pytest.approx(float(coint_pvalue(y, x)), rel=1e-12)
    assert math.isnan(_test_pvalue(panel, P, 59, 60))
    ghost = dataclasses.replace(P, pair_id=pair_id("AAA", "ZZZ"), x="ZZZ")
    assert math.isnan(_test_pvalue(panel, ghost, 60, 60))
    # One leg missing from a one-name panel: no p-value either (`_test_pvalue` m5, part 7).
    assert math.isnan(_test_pvalue(_Panel.of(frame[["AAA"]]), P, 60, 60))


def test_pvalues_at_both_ends_of_the_unit_interval_are_accepted() -> None:
    assert LivePair(P, pvalue=0.0).pvalue == 0.0
    assert LivePair(P, pvalue=1.0).pvalue == 1.0


def test_pending_parameters_on_a_flat_pair_are_refused_with_the_rule() -> None:
    with pytest.raises(ValueError, match=r"^params_next waits only on an open pair$"):
        LivePair(P, PairState(), params_next=P2)


def test_the_formation_stamps_its_day_on_every_selected_pair() -> None:
    world = planted_universe(91, n=820, noise_names=1)
    day = world.returns.index[530].date()
    adv = advance(
        PairBook.empty(FP),
        day,
        log_price_panel(world.returns),
        members=list(world.returns.columns),
        sectors=world.sectors,
        config=CFG,
        periods=PERIODS,
    )
    assert adv.formed is True and adv.selected == tuple(sorted(adv.book.pairs))
    assert adv.selected  # the planted pairs are found
    assert {live.params.formed for live in adv.book.pairs.values()} == {day}


# --- the pair book's format -----------------------------------------------------------------------


def test_the_book_fingerprint_is_the_digest_of_the_canonical_settings() -> None:
    raw = json.dumps(CFG.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    expected = hashlib.blake2b(raw.encode(), digest_size=16).hexdigest()
    assert book_fingerprint(CFG) == expected


def test_a_saved_book_keeps_every_field_and_is_plain_json() -> None:
    other = pair_id("CCC", "DDD")
    gappy = dataclasses.replace(P, pair_id=other, y="CCC", x="DDD", hurst=math.nan, formed=None)
    book = PairBook(
        FP,
        day=date(2024, 1, 16),
        formed=date(2024, 1, 2),
        since_formation=9,
        pairs={
            PID: LivePair(P, PairState(SpreadState.SHORT, 3), 0.01, params_next=P2),
            other: LivePair(gappy, PairState(locked=True)),
        },
    )
    data = book.to_dict()
    text = json.dumps(data, allow_nan=False)  # NaN is written as null
    assert data["day"] == "2024-01-16" and data["formed"] == "2024-01-02"
    row, gap = data["pairs"][PID], data["pairs"][other]
    assert row["params"]["formed"] == "2024-01-02"
    assert row["params_next"]["formed"] == "2024-01-16"
    assert row["params_next"]["hedge_ratio"] == 1.1
    assert (row["state"], row["held"], row["locked"]) == (SpreadState.SHORT.value, 3, False)
    assert gap["params"]["formed"] is None and gap["params"]["hurst"] is None
    assert gap["pvalue"] is None and gap["locked"] is True
    back = PairBook.from_dict(json.loads(text))
    assert (back.day, back.formed, back.since_formation) == (book.day, book.formed, 9)
    assert back.pairs[PID] == book.pairs[PID]  # params, state, p-value and params_next
    restored = back.pairs[other]
    assert restored.state == PairState(locked=True)
    assert restored.params.formed is None
    assert math.isnan(restored.params.hurst) and math.isnan(restored.pvalue)


# --- the pod ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    out = Lake(tmp_path_factory.mktemp("statarb_edges"))
    build_pairs_lake(out, planted_universe(91, n=820, noise_names=1))
    return out


def _config(atlas: AtlasConfig = ATLAS, **statarb: Any) -> PodConfig:
    base = atlas.pods[POD]
    assert base.statarb is not None
    return base.model_copy(update={"statarb": base.statarb.model_copy(update=statarb)})


def _pod(atlas: AtlasConfig = ATLAS, *, warmup: int = 2, **kwargs: Any) -> StatArbPod:
    return StatArbPod(POD, _config(atlas, warmup_months=warmup), atlas=atlas, **kwargs)


def _view(lake: Lake, day: date, atlas: AtlasConfig = ATLAS) -> DataView:
    return DataView(lake, day, atlas)


def _rationale(report: Any, start: str) -> str:
    d = report.details
    return (
        f"Stat-arb: {len(d['pairs'])} open pairs of {d['selected']} selected, "
        f"{d['names']} names, dollar-neutral per pair; {len(d['events'])} pair events "
        f"today; {len(report.proposal.exits)} exits; {d['replayed']} sessions replayed "
        f"({start})."
    )


def test_a_book_dated_on_the_cold_start_day_is_continued(lake: Lake) -> None:
    # warm-up 2 months: a draft on LAST cold-starts from the first session of December.
    pod = _pod()
    cold_from = CAL.sessions(date(2023, 12, 1), LAST)[0]
    pod.draft(PodContext(_view(lake, date(2023, 9, 5))))
    with capture_logs() as logs:
        far = pod.draft(PodContext(_view(lake, cold_from)))  # the book is too old: cold
        warm = pod.draft(PodContext(_view(lake, LAST)))  # the book is of `cold_from`: warm
    cold_logs = [e for e in logs if e["event"] == "statarb.cold_start"]
    assert len(cold_logs) == 1
    assert cold_logs[0]["pod"] == POD and cold_logs[0]["book_day"] == "2023-09-05"
    assert cold_logs[0]["log_level"] == "info"
    assert far.details["cold_start"] is True and far.details["formation_today"] is True
    assert warm.details["cold_start"] is False and warm.details["formation_today"] is False
    after = CAL.next_session(cold_from)
    assert warm.details["start"] == after.isoformat()
    assert warm.details["replayed"] == len(CAL.sessions(after, LAST))
    assert far.proposal.rationale == _rationale(far, "cold start")
    assert warm.proposal.rationale == _rationale(warm, "warm book")


def test_set_pair_book_forgets_the_book_before_the_day(lake: Lake) -> None:
    days = list(CAL.sessions(CAL.offset(LAST, -1), LAST))
    pod = _pod()
    pod.draft(PodContext(_view(lake, days[0])))
    pod.draft(PodContext(_view(lake, days[1])))  # warm: the pod keeps the book of days[0]
    other = _pod()
    other.draft(PodContext(_view(lake, days[1])))
    assert other.pair_book is not None
    pod.set_pair_book(other.pair_book)  # of days[1]: the book before it is not known
    report = pod.draft(PodContext(_view(lake, days[1])))
    fresh = _pod().draft(PodContext(_view(lake, days[1])))
    assert report.details["cold_start"] is True
    assert report.proposal == fresh.proposal


def test_a_name_whose_legs_net_to_zero_gets_no_weight(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = statarb_module.target_weights

    def with_a_zero(signals: Any, *, pair_gross: float) -> dict[str, float]:
        return {**real(signals, pair_gross=pair_gross), "ZZZ": 0.0}

    monkeypatch.setattr(statarb_module, "target_weights", with_a_zero)
    report = _pod().draft(PodContext(_view(lake, LAST)))
    weights = dict(report.proposal.target_weights or {})
    assert weights and "ZZZ" not in weights
    assert weights == report.details["weights"]


def test_a_view_with_other_settings_is_refused_with_the_rule(lake: Lake) -> None:
    other = ATLAS.model_copy(
        update={
            "quant": ATLAS.quant.model_copy(
                update={"statarb": ATLAS.quant.statarb.model_copy(update={"entry_z": 2.5})}
            )
        }
    )
    with pytest.raises(
        ConfigError, match="differ from the pod's: build the pod with the settings it trades with"
    ):
        _pod().draft(PodContext(_view(lake, LAST, other)))


def test_pair_gross_times_max_pairs_at_the_mandate_s_tolerance_is_accepted() -> None:
    cfg = _config()
    assert cfg.statarb is not None
    product = cfg.statarb.pair_gross * ATLAS.quant.statarb.max_pairs
    bound = product - GROSS_TOLERANCE
    for _ in range(64):  # the float whose sum with the tolerance is exactly the product
        if bound + GROSS_TOLERANCE == product:
            break
        bound = math.nextafter(bound, product if bound + GROSS_TOLERANCE < product else 0.0)
    assert bound + GROSS_TOLERANCE == product
    mandate = cfg.mandate.model_copy(update={"max_names": 80, "max_gross": bound})
    StatArbPod(POD, cfg.model_copy(update={"mandate": mandate}), atlas=ATLAS)


def test_the_pod_reads_the_members_of_its_configured_universe(lake: Lake, tmp_path: Path) -> None:
    # The same names under another index: the pod must read its own universe, not `sp500`.
    universe = planted_universe(91, n=820, noise_names=1)
    alt = Lake(tmp_path / "alt")
    build_pairs_lake(alt, universe)
    membership = pd.DataFrame(
        {
            "index_id": "ALT",
            "symbol": list(universe.sectors.index),
            "start_date": date(2010, 1, 4),
            "end_date": None,
        }
    )
    alt.write_table("index_membership", membership, mode="overwrite")
    atlas = AtlasConfig.model_validate(
        {
            "data": {
                "universes": {
                    **{k: u.model_dump() for k, u in ATLAS.data.universes.items()},
                    "alt": {"description": "the pairs world", "index": "ALT"},
                }
            },
            "quant": {"statarb": {"universe": "alt"}},
        }
    )
    base = atlas.pods[POD]
    assert base.statarb is not None
    config = base.model_copy(
        update={
            "universe": "alt",
            "statarb": base.statarb.model_copy(update={"warmup_months": 2}),
        }
    )
    view = DataView(alt, LAST, atlas)
    with pytest.raises(DataError):  # no `SP500` rows in this lake
        view.members_on(LAST, "sp500")
    report = StatArbPod(POD, config, atlas=atlas).draft(PodContext(view))
    expected = _pod().draft(PodContext(_view(lake, LAST)))
    assert report.details["selected"] == expected.details["selected"] > 0
    assert report.proposal.target_weights == expected.proposal.target_weights


def test_the_pod_counts_its_sessions_on_the_run_s_calendar(lake: Lake) -> None:
    # warm-up 2 months: a cold start on LAST begins in December 2023. The view reads on the
    # full calendar, but its config's calendar starts on 2023-12-15, so the pod cannot list
    # the sessions from 2023-12-01 and refuses; the default calendar would list them
    # (`StatArbPod.draft` m12).
    atlas = ATLAS.model_copy(
        update={"calendar": ATLAS.calendar.model_copy(update={"start": date(2023, 12, 15)})}
    )
    view = DataView(lake, LAST, atlas, calendar=CAL)
    with pytest.raises(ValueError, match=r"^2023-12-01 is outside the calendar"):
        _pod(atlas).draft(PodContext(view))


def test_the_pod_reads_formation_rows_before_its_first_replayed_session(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A cold draft on LAST replays the sessions from December 2023 on the returns known at
    # LAST: `formation` rows before the first replayed session and one per later session but
    # the last (today's bar is not known yet). The pair parameters, the stored intercept
    # included, are fitted on log prices cumulated from that first row (`_replay` m10).
    asked: list[int] = []
    real = DataView.returns

    def spy(self: DataView, symbols: Any, lookback: int) -> pd.DataFrame:
        asked.append(lookback)
        return real(self, symbols, lookback)

    monkeypatch.setattr(DataView, "returns", spy)
    _pod().draft(PodContext(_view(lake, LAST)))
    replayed = CAL.sessions(date(2023, 12, 1), LAST)
    assert asked == [ATLAS.quant.statarb.formation + len(replayed) - 1]


def test_a_restored_book_that_never_formed_reports_no_formation(lake: Lake) -> None:
    # A saved book may carry a day and no formation (nothing refuses one). Continued on the
    # next session of the same month it does not form, and the details say `formed` None
    # rather than failing (`_details` m47).
    days = list(CAL.sessions(CAL.offset(LAST, -1), LAST))
    pod = _pod()
    pod.set_pair_book(PairBook(book_fingerprint(ATLAS.quant.statarb), day=days[0]))
    report = pod.draft(PodContext(_view(lake, days[1])))
    assert report.details["cold_start"] is False and report.details["formation_today"] is False
    assert report.details["formed"] is None
