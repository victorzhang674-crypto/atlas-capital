"""Stage 39 Task 4 (plan R1, D3): the Systematic pod's signal journal and its point-in-time IC.

The IC tests run on the Stage 23 pairs lake (20 names, 600 sessions to 2024-02-29): a journal
whose composite is the Stage 17 forward-return label itself must show an IC of exactly 1 (and
-1 for its negative), which pins the label's alignment (close(d) -> close(d + h))."""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest
from statarb_world import AS_OF, CAL, build_pairs_lake, planted_universe

from atlas.agents.pods.systematic import (
    SignalJournal,
    journal_fingerprint,
    journal_ic_history,
    merge_ic,
)
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, LookAheadError
from atlas.core.pit import tag_label
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.data.view import DataView
from atlas.quant.alpha.multifactor import COMPOSITE
from atlas.quant.research.labels import forward_returns

CFG = AtlasConfig()
H = 5


def _frame(values: dict[str, dict[str, float]]) -> pd.DataFrame:
    """symbol -> {column: value}."""
    out = pd.DataFrame.from_dict(values, orient="index").astype("float64")
    out.index.name = "symbol"
    return out


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    lake = Lake(tmp_path_factory.mktemp("journal") / "lake", registry=DEFAULT_REGISTRY.copy())
    build_pairs_lake(lake, planted_universe(7))
    return lake


def _view(lake: Lake, day: date) -> DataView:
    return DataView(lake, day, CFG)


# --- the journal as a value -----------------------------------------------------------------------


def test_record_replaces_the_same_day_and_leaves_the_old_journal_alone() -> None:
    d1, d2 = date(2024, 1, 8), date(2024, 1, 16)
    empty = SignalJournal.empty("fp")
    one = empty.record(d1, _frame({"A": {"x": 1.0, COMPOSITE: 0.5}}))
    assert empty.days == () and one.days == (d1,)
    again = one.record(d1, _frame({"A": {"x": 2.0, COMPOSITE: -0.5}}))
    assert again.days == (d1,)
    assert again.entries[d1].loc["A", "x"] == 2.0
    assert one.entries[d1].loc["A", "x"] == 1.0
    two = again.record(d2, _frame({"B": {"x": 3.0}}))
    assert two.days == (d1, d2)


def test_record_copies_and_checks_the_frame() -> None:
    frame = _frame({"A": {"x": 1.0}})
    j = SignalJournal.empty("fp").record(date(2024, 1, 8), frame)
    frame.loc["A", "x"] = 9.0
    assert j.entries[date(2024, 1, 8)].loc["A", "x"] == 1.0
    with pytest.raises(LookAheadError):
        SignalJournal.empty("fp").record(date(2024, 1, 8), tag_label(frame))
    dup = pd.DataFrame({"x": [1.0, 2.0]}, index=pd.Index(["A", "A"], name="symbol"))
    with pytest.raises(ValueError, match="twice"):
        SignalJournal.empty("fp").record(date(2024, 1, 8), dup)


def test_trim_keeps_the_ic_window() -> None:
    day = date(2024, 6, 3)
    j = SignalJournal.empty("fp")
    for d in (date(2024, 3, 3), date(2024, 3, 4), date(2024, 5, 31)):
        j = j.record(d, _frame({"A": {"x": 1.0}}))
    # `trailing_ic` keeps ICs dated after day - window: 2024-03-03 is out, 03-04 is in.
    assert j.trim(day, window_months=3).days == (date(2024, 3, 4), date(2024, 5, 31))
    assert j.trim(day, window_months=1).days == (date(2024, 5, 31),)


def test_serialises_to_json_and_back() -> None:
    j = (
        SignalJournal.empty("fp-1")
        .record(date(2024, 1, 8), _frame({"A": {"x": 1.5, COMPOSITE: np.nan}, "B": {"x": -2.0}}))
        .record(date(2024, 1, 16), _frame({"C": {"x": 0.25, COMPOSITE: 1.0}}))
    )
    text = json.dumps(j.to_dict())
    back = SignalJournal.from_dict(json.loads(text))
    assert back.fingerprint == "fp-1" and back.days == j.days
    for d in j.days:
        pd.testing.assert_frame_equal(back.entries[d], j.entries[d])
    assert back.to_dict() == j.to_dict()


def test_a_journal_of_other_settings_is_refused() -> None:
    j = SignalJournal.empty("fp-1")
    j.require("fp-1")
    with pytest.raises(ConfigError, match="other settings"):
        j.require("fp-2")


def test_fingerprint_follows_the_alpha_and_factor_settings() -> None:
    base = journal_fingerprint(CFG)
    assert base == journal_fingerprint(AtlasConfig())
    other_alpha = AtlasConfig.model_validate({"quant": {"alpha": {"multifactor": {"horizon": 10}}}})
    other_factors = AtlasConfig.model_validate({"quant": {"factors": {"winsor_lower": 0.02}}})
    assert len({base, journal_fingerprint(other_alpha), journal_fingerprint(other_factors)}) == 3
    # Settings the signal does not depend on do not change it.
    other_pairs = AtlasConfig.model_validate({"quant": {"statarb": {"entry_z": 2.5}}})
    assert journal_fingerprint(other_pairs) == base


# --- the point-in-time IC -------------------------------------------------------------------------


def _decisions(n: int, last_label: date) -> list[date]:
    """`n` weekly decision sessions whose `H`-session labels close by `last_label`."""
    last = CAL.offset(last_label, -H)
    return [CAL.offset(last, -5 * k) for k in reversed(range(n))]


def _label_journal(lake: Lake, days: list[date]) -> tuple[SignalJournal, list[str]]:
    """A journal whose composite on each day is that day's Stage 17 `H`-session label (and
    whose `neg` component is minus it)."""
    view = _view(lake, AS_OF)
    symbols = view.universe()
    fwd = forward_returns(lambda d: _view(lake, d), days, symbols, [H], config=CFG).horizon(H)
    j = SignalJournal.empty("fp")
    for d in days:
        row = fwd.loc[pd.Timestamp(d)].to_numpy(dtype="float64")
        frame = pd.DataFrame(
            {COMPOSITE: row, "neg": -row}, index=pd.Index(list(fwd.columns), name="symbol")
        )
        j = j.record(d, frame)
    return j, symbols


def test_a_journal_of_the_label_itself_has_an_ic_of_one(lake: Lake) -> None:
    days = _decisions(6, CAL.prev_session(AS_OF))
    j, symbols = _label_journal(lake, days)
    assert len(symbols) == 20
    ic = journal_ic_history(j, _view(lake, AS_OF), H, min_names=5)
    assert list(ic.index.date) == days
    assert set(ic.columns) == {COMPOSITE, "neg"}
    np.testing.assert_allclose(ic[COMPOSITE].to_numpy(), 1.0, atol=1e-12)
    np.testing.assert_allclose(ic["neg"].to_numpy(), -1.0, atol=1e-12)


def test_a_label_off_by_one_session_is_not_an_ic_of_one(lake: Lake) -> None:
    """The planted composite is the label of the session before: the journal must not line it
    up (an IC well below 1)."""
    days = _decisions(6, CAL.prev_session(AS_OF))
    early = [CAL.prev_session(d) for d in days]
    shifted, _ = _label_journal(lake, early)
    moved = SignalJournal.empty("fp")
    for d, e in zip(days, early, strict=True):
        moved = moved.record(d, shifted.entries[e])
    ic = journal_ic_history(moved, _view(lake, AS_OF), H, min_names=5)
    assert (ic[COMPOSITE] < 0.999).all()


def test_only_labels_known_at_the_decision_count(lake: Lake) -> None:
    day = CAL.offset(AS_OF, -20)  # a decision with bars through the session before it
    known = CAL.offset(CAL.prev_session(day), -H)  # its label closes the session before `day`
    unknown = CAL.offset(day, -H)  # its label closes on `day` itself: not yet known
    j = SignalJournal.empty("fp")
    for d in (known, unknown):
        j = j.record(d, _frame({f"S{i}": {COMPOSITE: float(i)} for i in range(8)}))
    ic = journal_ic_history(j, _view(lake, day), H, min_names=5)
    assert list(ic.index.date) == [known]


def test_no_known_entry_gives_an_empty_history(lake: Lake) -> None:
    day = CAL.offset(AS_OF, -20)
    j = SignalJournal.empty("fp").record(
        CAL.prev_session(day), _frame({"A": {COMPOSITE: 1.0, "x": 2.0}})
    )
    ic = journal_ic_history(j, _view(lake, day), H, min_names=5)
    assert ic.empty and ic.index.name == "date"
    assert journal_ic_history(SignalJournal.empty("fp"), _view(lake, day), H, min_names=5).empty


def test_merge_ic_prefers_the_journal_on_a_shared_date() -> None:
    idx = pd.DatetimeIndex(pd.to_datetime(["2024-01-08", "2024-01-16"]), name="date")
    seed = pd.DataFrame({COMPOSITE: [0.1, 0.2], "x": [0.3, 0.4]}, index=idx)
    own = pd.DataFrame(
        {COMPOSITE: [0.9, 0.8]},
        index=pd.DatetimeIndex(pd.to_datetime(["2024-01-16", "2024-01-22"]), name="date"),
    )
    got = merge_ic(seed, own)
    assert got is not None
    assert list(got.index.strftime("%Y-%m-%d")) == ["2024-01-08", "2024-01-16", "2024-01-22"]
    assert list(got[COMPOSITE]) == [0.1, 0.9, 0.8]
    assert got["x"].iloc[0] == 0.3 and np.isnan(got["x"].iloc[1])
    assert merge_ic(None, own) is not None
    assert merge_ic(seed, own.iloc[:0]) is not None
    assert merge_ic(None, own.iloc[:0]) is None
    assert merge_ic(None, None) is None


def test_merge_ic_refuses_a_label() -> None:
    idx = pd.DatetimeIndex(pd.to_datetime(["2024-01-08"]), name="date")
    with pytest.raises(LookAheadError):
        merge_ic(tag_label(pd.DataFrame({COMPOSITE: [0.1]}, index=idx)), None)


# --- from the audit (Task 10, A8) -----------------------------------------------------------------


def test_merge_ic_keeps_the_seed_only_before_the_journal_starts() -> None:
    # From its first recorded day the journal covers the period: a seed IC dated on or after
    # it would count the same returns twice (the journal's weekly ICs and the seed's), which
    # inflates the trailing IC's observations and t-stat.
    idx = pd.DatetimeIndex(
        pd.to_datetime(["2024-01-08", "2024-01-16", "2024-01-22", "2024-01-29"]), name="date"
    )
    seed = pd.DataFrame({COMPOSITE: [0.1, 0.2, 0.3, 0.4]}, index=idx)
    own = pd.DataFrame(
        {COMPOSITE: [0.9]}, index=pd.DatetimeIndex(pd.to_datetime(["2024-01-22"]), name="date")
    )
    got = merge_ic(seed, own, journal_start=date(2024, 1, 16))
    assert got is not None
    assert list(got.index.strftime("%Y-%m-%d")) == ["2024-01-08", "2024-01-22"]
    assert list(got[COMPOSITE]) == [0.1, 0.9]
    # No journal ICs known yet: the seed still stops at the journal's start.
    early = merge_ic(seed, None, journal_start=date(2024, 1, 22))
    assert early is not None and list(early[COMPOSITE]) == [0.1, 0.2]
    # Every seed row on or after the start and no journal IC: nothing.
    assert merge_ic(seed, None, journal_start=date(2024, 1, 1)) is None
    # Without a start (an empty journal) the whole seed is used.
    whole = merge_ic(seed, None)
    assert whole is not None and len(whole) == 4
