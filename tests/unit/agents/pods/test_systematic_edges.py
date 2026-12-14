"""Stage 39 Task 10 (mutation testing): Systematic pod behaviour the first mutmut run showed
was not pinned. Covered here:
- the sector quotas' edge cases and tie rule;
- a NaN sector;
- the hold band's trimming order and the entry order;
- the unbalanced side cap and the `no_edge` exit of a zero-confidence name;
- the journal's fingerprint, entry format and error messages;
- `merge_ic`'s output format;
- the IC statistics (prior, NaN t-stat, reliability clip);
- the factor-store cache;
- the report's details and rationale."""

import hashlib
import json
import math
import re
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest
from alpha_world import CAL, EQUITY_AS_OF, build_equity_world, equity_config
from factor_world import FactorWorld

from atlas.agents.pods.base import PodBook, PodContext
from atlas.agents.pods.systematic import (
    UNKNOWN_SECTOR,
    ExitReason,
    SignalJournal,
    SystematicFactorPod,
    _group_of,
    _pick_side,
    journal_fingerprint,
    journal_ic_history,
    merge_ic,
    sector_quotas,
    select_book,
    systematic_factory,
)
from atlas.core.config import AtlasConfig, PodConfig, SystematicPodConfig
from atlas.core.errors import ConfigError, LookAheadError
from atlas.core.pit import tag_label
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.quant.alpha.calibration import trailing_ic
from atlas.quant.alpha.multifactor import COMPOSITE, component_frame

POD = "systematic"
DAY = date(2024, 3, 4)


def _alpha(rows: dict[str, tuple[float, float, float]]) -> pd.DataFrame:
    """An alpha frame from `symbol -> (score, exp_return_ann, confidence)`."""
    return pd.DataFrame(
        {
            "score": [r[0] for r in rows.values()],
            "exp_return_ann": [r[1] for r in rows.values()],
            "confidence": [r[2] for r in rows.values()],
        },
        index=pd.Index(list(rows), name="symbol"),
    ).sort_index()


def _up(scores: dict[str, float]) -> pd.DataFrame:
    """Long candidates: expected return 0.05 x score, confidence 0.5."""
    return _alpha({s: (v, 0.05 * v, 0.5) for s, v in scores.items()})


# --- sector quotas and the selection rules ------------------------------------------------------


def test_sector_quota_edge_cases() -> None:
    with pytest.raises(ValueError, match=r"^n must be a non-negative int, got -1$"):
        sector_quotas({"a": 1}, -1)
    assert sector_quotas({"a": 1}, 1) == {"a": 1}  # one name, one slot
    assert sector_quotas({"a": 1}, 5, {"a": 10}) == {"a": 1}  # a cap above the count
    # Equal remainders (0.5 each): the group with more names gets the last slot.
    assert sector_quotas({"a": 1, "b": 3}, 2) == {"a": 0, "b": 2}


def test_a_negative_cap_is_refused() -> None:
    # Like a negative count: without the check a negative cap became a negative quota
    # ({"a": -1, "b": 2} here). Audit A9, part 7.
    with pytest.raises(ValueError, match=r"^every cap must be >= 0, got \{'a': -1, 'b': 2\}$"):
        sector_quotas({"a": 3, "b": 2}, 4, {"a": -1, "b": 2})
    assert sector_quotas({"a": 3, "b": 2}, 4, {"a": 0, "b": 2}) == {"a": 0, "b": 2}


def test_a_nan_sector_is_the_unknown_group() -> None:
    sectors = pd.Series({"A": np.nan, "B": "Tech"}, dtype="object")
    groups = _group_of(sectors, pd.Index(["A", "B", "C"]), True)
    assert groups == {"A": UNKNOWN_SECTOR, "B": "Tech", "C": UNKNOWN_SECTOR}


def test_the_band_trims_the_name_furthest_past_its_quota() -> None:
    # g1 quota 3 (band 5), g2 quota 1 (band 2); three held names in band, room for two.
    alpha = _up({"c": 3.0, "d": 2.5, "a": 2.0, "e": 3.0, "b": 2.0})
    groups = {"a": "g1", "c": "g1", "d": "g1", "b": "g2", "e": "g2"}
    side = _pick_side(
        alpha, groups, {"g1": 3, "g2": 1}, frozenset("abc"), sign=1, total=2, hold_band=0.5
    )
    # rank - quota: a 3-3 = 0, b 2-1 = 1, c 1-3 = -2: b is furthest past its quota.
    assert side.trimmed == frozenset("b")
    assert side.names == ("a", "c")


def test_a_band_tie_trims_the_weaker_score() -> None:
    # x (g1, rank 3, quota 2) and y (g2, rank 2, quota 1) are both one past their quota.
    alpha = _up({"g1a": 3.0, "g1b": 2.5, "x": 0.5, "g2a": 3.0, "y": 2.0})
    groups = {"g1a": "g1", "g1b": "g1", "x": "g1", "g2a": "g2", "y": "g2"}
    held = frozenset({"x", "y", "g1a"})
    side = _pick_side(alpha, groups, {"g1": 2, "g2": 1}, held, sign=1, total=2, hold_band=0.5)
    assert side.trimmed == frozenset({"x"})  # score 0.5 < 2.0
    assert side.names == ("g1a", "y")


def test_entries_of_equal_rank_go_to_the_stronger_score_first() -> None:
    alpha = _up({"a": 3.0, "b": 1.0})
    side = _pick_side(
        alpha,
        {"a": "g1", "b": "g2"},
        {"g1": 1, "g2": 1},
        frozenset(),
        sign=1,
        total=1,
        hold_band=0.5,
    )
    assert side.names == ("a",)


def test_an_unbalanced_side_may_take_more_than_half_the_names() -> None:
    alpha = _alpha({f"S{i}": (6.0 - i, 0.05 * (6.0 - i), 0.5) for i in range(10)})
    settings = SystematicPodConfig(n_long=6, n_short=1, sector_balanced=False)
    sel = select_book(alpha, pd.Series(dtype="object"), PodBook.empty(POD, DAY), settings)
    assert sel.longs == ("S0", "S1", "S2", "S3", "S4", "S5")  # the six positive scores


def test_an_alpha_frame_of_objects_selects_as_floats() -> None:
    alpha = _up({"A": 3.0, "B": 2.0, "C": -1.0, "D": -2.0})
    sectors = pd.Series({"A": "Tech", "B": "Tech", "C": "Tech", "D": "Tech"})
    settings = SystematicPodConfig(n_long=1, n_short=1)
    book = PodBook.empty(POD, DAY)
    as_float = select_book(alpha, sectors, book, settings)
    assert select_book(alpha.astype(object), sectors, book, settings) == as_float


def test_a_held_name_with_zero_confidence_exits_for_no_edge() -> None:
    alpha = _alpha({"A": (3.0, 0.15, 0.5), "B": (2.0, 0.10, 0.5), "Z": (1.0, 0.05, 0.0)})
    book = PodBook(POD, DAY, {"Z": 0.01})
    settings = SystematicPodConfig(n_long=1, n_short=1, sector_balanced=False)
    sel = select_book(alpha, pd.Series(dtype="object"), book, settings)
    assert dict(sel.exited) == {"Z": ExitReason.NO_EDGE}


# --- the journal ------------------------------------------------------------------------------


def test_the_journal_fingerprint_is_the_digest_of_the_canonical_settings() -> None:
    config = AtlasConfig()
    payload = {
        "multifactor": config.quant.alpha.multifactor.model_dump(mode="json"),
        "factors": config.quant.factors.model_dump(mode="json"),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    assert journal_fingerprint(config) == hashlib.blake2b(raw, digest_size=16).hexdigest()


def test_a_journal_entry_is_cleaned_to_floats_with_string_labels() -> None:
    frame = pd.DataFrame({"momentum": [1, 2]}, index=["B", "A"])
    entry = SignalJournal("f").record(DAY, frame).entries[DAY]
    assert entry["momentum"].dtype == np.float64
    assert entry.index.name == "symbol"
    assert entry.index.dtype == object and entry.columns.dtype == object
    assert list(entry.index) == ["A", "B"]


def test_journal_entry_errors_name_the_problem() -> None:
    journal = SignalJournal("f")
    with pytest.raises(LookAheadError, match="the journal entry is a forward-return label"):
        journal.record(DAY, tag_label(pd.DataFrame({"m": [1.0]}, index=["A"])))
    names = ["A", "B", "C", "D", "E", "F"]
    twice = pd.DataFrame({"m": [0.0] * 12}, index=names * 2)
    message = "a journal entry names ['A', 'B', 'C', 'D', 'E'] twice"
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        journal.record(DAY, twice)


def test_trim_keeps_the_fingerprint() -> None:
    journal = SignalJournal("abc").record(DAY, pd.DataFrame({"m": [1.0]}, index=["A"]))
    assert journal.trim(DAY, window_months=1).fingerprint == "abc"


def test_merge_ic_returns_dated_floats_and_names_a_label() -> None:
    seed = pd.DataFrame({COMPOSITE: [0.01, 0.02]}, index=["2023-01-02", "2023-02-01"], dtype=object)
    merged = merge_ic(seed, None)
    assert merged is not None
    assert merged.index.name == "date" and isinstance(merged.index, pd.DatetimeIndex)
    assert merged[COMPOSITE].dtype == np.float64
    with pytest.raises(LookAheadError, match="the IC history is a forward-return label"):
        merge_ic(tag_label(seed.astype("float64")), None)


# --- the pod on the Stage 22 equity world ---------------------------------------------------------


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> FactorWorld:
    return build_equity_world(Lake(tmp_path_factory.mktemp("systematic_edges")))


def _atlas(**multifactor: object) -> AtlasConfig:
    base = equity_config(**multifactor)
    research = base.quant.research.model_copy(update={"min_names": 5})
    return base.model_copy(update={"quant": base.quant.model_copy(update={"research": research})})


def _pod_config(atlas: AtlasConfig) -> PodConfig:
    return atlas.pods[POD]


def _view(world: FactorWorld, atlas: AtlasConfig, day: date = EQUITY_AS_OF) -> DataView:
    return DataView(world.lake, day, atlas)


def test_an_unknown_ic_history_keeps_the_journal_s_columns(world: FactorWorld) -> None:
    atlas = _atlas()
    frame = pd.DataFrame({"momentum": [1.0], COMPOSITE: [0.5]}, index=["A"])
    journal = SignalJournal("f").record(EQUITY_AS_OF, frame)  # its label is not known yet
    out = journal_ic_history(journal, _view(world, atlas), 21, min_names=5)
    assert out.empty and list(out.columns) == ["momentum", COMPOSITE]
    assert (out.dtypes == np.float64).all()
    assert out.index.name == "date"


def _weekly_ic(values: list[float]) -> pd.DataFrame:
    """An IC history of `values` dated weekly, the last 10 weeks before the equity as-of."""
    days = pd.date_range(
        end=pd.Timestamp(EQUITY_AS_OF) - pd.Timedelta(weeks=10), periods=len(values), freq="7D"
    )
    return pd.DataFrame({COMPOSITE: values}, index=pd.DatetimeIndex(days, name="date"))


def _trailing_t(ic: pd.DataFrame, atlas: AtlasConfig, view: DataView) -> tuple[float, float, int]:
    cfg = atlas.quant.alpha.multifactor
    row = trailing_ic(
        ic,
        view.day,
        cfg.horizon,
        window_months=cfg.ic_window_months,
        min_obs=cfg.ic_min_obs,
        calendar=CAL,
    ).loc[COMPOSITE]
    return float(row["mean"]), float(row["t_stat"]), int(row["n_obs"])


def test_too_few_known_ics_give_the_prior_with_their_count(world: FactorWorld) -> None:
    atlas = _atlas(ic_min_obs=5)
    view = _view(world, atlas)
    pod = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas)
    stats = pod._ic_stats(_weekly_ic([0.05, 0.02, 0.04]), view)
    cfg = atlas.quant.alpha.multifactor
    assert (stats.source, stats.used, stats.reliability) == (
        "prior",
        cfg.ic_prior,
        cfg.prior_confidence,
    )
    assert stats.n_obs == 3 and math.isnan(stats.mean) and math.isnan(stats.t_stat)


def test_a_constant_ic_has_no_t_stat_and_no_reliability(world: FactorWorld) -> None:
    atlas = _atlas(ic_min_obs=3)
    pod = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas)
    stats = pod._ic_stats(_weekly_ic([0.05] * 6), _view(world, atlas))
    assert stats.source == "history" and stats.used == pytest.approx(0.05)
    assert math.isnan(stats.t_stat) and stats.reliability == 0.0


@pytest.mark.parametrize("ratio", [0.5, 1.5])
def test_reliability_is_t_over_t_full_clipped_to_one(world: FactorWorld, ratio: float) -> None:
    ic = _weekly_ic([0.05, 0.01, 0.07, 0.02, 0.06, 0.03, 0.04, 0.00])
    probe = _atlas(ic_min_obs=3)
    mean, t, _ = _trailing_t(ic, probe, _view(world, probe))
    assert mean > 0 and t > 0
    atlas = _atlas(ic_min_obs=3, t_full=t / ratio)  # t / t_full = ratio
    pod = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas)
    stats = pod._ic_stats(ic, _view(world, atlas))
    assert stats.reliability == pytest.approx(min(ratio, 1.0), rel=1e-12)


class _SpyStore:
    """A factor store with no stored panel that records the days it was asked for."""

    def __init__(self) -> None:
        self.days: list[Any] = []

    def read_on(self, as_of: Any) -> None:
        self.days.append(as_of)
        return None


def test_the_pod_and_its_factory_ask_the_factor_store_for_the_day(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    spy = _SpyStore()
    SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas, factor_store=spy).draft(
        PodContext(view)
    )
    assert spy.days == [view.as_of]
    built = _SpyStore()
    pod = systematic_factory(factor_store=built)(POD, _pod_config(atlas), atlas)
    pod.draft(PodContext(view))
    assert built.days == [view.as_of]


def test_the_report_names_its_components_counts_and_reasons(world: FactorWorld) -> None:
    atlas = _atlas()
    view = _view(world, atlas)
    report = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas).draft(PodContext(view))
    d = report.details
    panel = component_frame(view, config=atlas.quant.alpha.multifactor)
    assert d["components"] == [str(c) for c in panel.values.columns]
    longs, shorts = d["longs"], d["shorts"]
    assert sum(c[0] for c in d["counts"].values()) == len(longs) > 0
    assert sum(c[1] for c in d["counts"].values()) == len(shorts) > 0
    ic = d["ic"]
    assert report.proposal.rationale == (
        f"Systematic factor: {len(longs)} long, {len(shorts)} short of {d['scored']} scored "
        f"names; IC {ic['used']:.4f} from the {ic['source']}, reliability "
        f"{ic['reliability']:.2f}; {len(d['kept'])} kept by the hold band, "
        f"{len(d['entered'])} entered, {len(d['exits'])} exits."
    )


def test_a_view_with_other_scoring_settings_is_refused_with_the_rule(world: FactorWorld) -> None:
    atlas = _atlas()
    pod = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas)
    with pytest.raises(
        ConfigError,
        match=(
            r"^systematic: the view's quant\.alpha\.multifactor / quant\.factors settings "
            r"differ from the pod's: build the pod with the settings it scores with$"
        ),
    ):
        pod.draft(PodContext(_view(world, _atlas(ic_min_obs=7))))


# --- the run's calendar (part 7: the calendar-config survivors) --------------------------------


def _with_calendar(atlas: AtlasConfig, **bounds: date) -> AtlasConfig:
    return atlas.model_copy(update={"calendar": atlas.calendar.model_copy(update=bounds)})


def test_the_journal_s_labels_are_dated_on_the_run_s_calendar(world: FactorWorld) -> None:
    # The view reads on the full calendar, but its config's calendar ends a week after the
    # as-of day: the 21-session label of an entry on that day cannot be dated on it and is
    # refused. The default calendar (to 2030) would date it (journal_ic_history m2).
    atlas = _with_calendar(_atlas(), end=EQUITY_AS_OF + timedelta(days=7))
    frame = pd.DataFrame({COMPOSITE: [0.5]}, index=["A"])
    journal = SignalJournal("f").record(EQUITY_AS_OF, frame)
    view = DataView(world.lake, EQUITY_AS_OF, atlas, calendar=CAL)
    with pytest.raises(ValueError, match="outside the calendar"):
        journal_ic_history(journal, view, 21, min_names=5)


def test_the_trailing_ic_is_dated_on_the_run_s_calendar(world: FactorWorld) -> None:
    # The config's calendar starts three weeks before the as-of day, after every IC's date:
    # the ICs cannot be dated on it and are refused; the default calendar would date them
    # (`_ic_stats` m32).
    atlas = _with_calendar(_atlas(ic_min_obs=3), start=EQUITY_AS_OF - timedelta(weeks=3))
    pod = SystematicFactorPod(POD, _pod_config(atlas), atlas=atlas)
    view = DataView(world.lake, EQUITY_AS_OF, atlas, calendar=CAL)
    with pytest.raises(ValueError, match="outside the calendar"):
        pod._ic_stats(_weekly_ic([0.05] * 6), view)
