"""Stage 39 Task 3 (plan D2, R2-R4): the Systematic pod's selection rules: sector quotas, the
top / bottom per sector, the edge rule, the hold band, and the acceptance test that the band
reduces turnover."""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from atlas.agents.pods.base import PodBook
from atlas.agents.pods.systematic import (
    UNKNOWN_SECTOR,
    ExitReason,
    Selection,
    sector_quotas,
    select_book,
)
from atlas.core.config import SystematicPodConfig

DAY = date(2024, 3, 4)


def _alpha(rows: dict[str, tuple[float, float, float]]) -> pd.DataFrame:
    """An alpha frame from `symbol -> (score, exp_return_ann, confidence)`."""
    frame = pd.DataFrame(
        {
            "score": [r[0] for r in rows.values()],
            "exp_return_ann": [r[1] for r in rows.values()],
            "confidence": [r[2] for r in rows.values()],
        },
        index=pd.Index(list(rows), name="symbol"),
    )
    return frame.sort_index()


def _scored(scores: dict[str, float], *, ic: float = 0.05, conf: float = 0.5) -> pd.DataFrame:
    """Scores with Grinold-like expected returns `ic x score` (same sign as the score)."""
    return _alpha({s: (z, ic * z, conf) for s, z in scores.items()})


def _sectors(mapping: dict[str, str | None]) -> pd.Series:
    return pd.Series(mapping, dtype="object")


def _book(weights: dict[str, float]) -> PodBook:
    return PodBook("systematic", DAY, weights)


def _settings(**kw: object) -> SystematicPodConfig:
    return SystematicPodConfig.model_validate(kw)


# --- sector quotas --------------------------------------------------------------------------------


def test_quotas_largest_remainder() -> None:
    # 10 slots over 50/30/20 names: 5 / 3 / 2 exactly.
    assert sector_quotas({"A": 50, "B": 30, "C": 20}, 10) == {"A": 5, "B": 3, "C": 2}
    # 4 slots over 5/3/2: raw 2.0 / 1.2 / 0.8 -> floors 2/1/0, the remainder goes to C (0.8).
    assert sector_quotas({"A": 5, "B": 3, "C": 2}, 4) == {"A": 2, "B": 1, "C": 1}


def test_quotas_ties_go_to_the_larger_then_the_first_sector() -> None:
    # 1 slot over two equal sectors: the first by name.
    assert sector_quotas({"B": 10, "A": 10}, 1) == {"A": 1, "B": 0}
    # 2 slots over 6 / 3 / 3 names: raw 1.0 / 0.5 / 0.5; the tied remainder goes to B.
    assert sector_quotas({"A": 6, "B": 3, "C": 3}, 2) == {"A": 1, "B": 1, "C": 0}


def test_quotas_respect_caps_and_move_the_excess() -> None:
    # Caps bind: A can take 1, so the other slots go to B and C.
    got = sector_quotas({"A": 10, "B": 5, "C": 5}, 6, caps={"A": 1, "B": 5, "C": 5})
    assert got["A"] == 1
    assert sum(got.values()) == 6
    assert got == {"A": 1, "B": 3, "C": 2}  # B first on the tie (same count, name order)


def test_quotas_never_exceed_the_capacity() -> None:
    assert sector_quotas({"A": 2, "B": 1}, 10, caps={"A": 1, "B": 0}) == {"A": 1, "B": 0}
    assert sector_quotas({}, 5) == {}
    assert sector_quotas({"A": 0, "B": 4}, 3) == {"A": 0, "B": 3}


def test_quotas_refuse_bad_inputs() -> None:
    with pytest.raises(ValueError, match="n"):
        sector_quotas({"A": 2}, -1)
    with pytest.raises(ValueError, match="count"):
        sector_quotas({"A": -1}, 1)
    with pytest.raises(ValueError, match="cap"):
        sector_quotas({"A": 2}, 1, caps={"B": 1})


@given(
    counts=st.dictionaries(
        st.sampled_from(["A", "B", "C", "D", "E"]), st.integers(0, 60), min_size=1
    ),
    n=st.integers(0, 120),
)
@settings(max_examples=200, deadline=None)
def test_quotas_property(counts: dict[str, int], n: int) -> None:
    caps = {k: v // 2 for k, v in counts.items()}
    got = sector_quotas(counts, n, caps=caps)
    assert set(got) == set(counts)
    assert sum(got.values()) == min(n, sum(caps.values()))
    assert all(0 <= got[k] <= caps[k] for k in counts)


# --- selection ------------------------------------------------------------------------------------

# Two sectors of six names, one sector of two, one name without a sector.
SCORES = {
    "A1": 2.0, "A2": 1.0, "A3": 0.5, "A4": -0.5, "A5": -1.0, "A6": -2.0,
    "B1": 1.5, "B2": 0.8, "B3": 0.2, "B4": -0.2, "B5": -0.8, "B6": -1.5,
    "C1": 0.4, "C2": -0.4,
    "U1": 0.9,
}  # fmt: skip
SECTORS = _sectors(
    {**{f"A{i}": "Alpha" for i in range(1, 7)}, **{f"B{i}": "Beta" for i in range(1, 7)}}
    | {"C1": "Gamma", "C2": "Gamma", "U1": None}
)


def test_top_and_bottom_per_sector_with_balanced_quotas() -> None:
    sel = select_book(_scored(SCORES), SECTORS, _book({}), _settings(n_long=4, n_short=4))
    # Scored counts 6 / 6 / 2 / 1 -> raw 1.6 / 1.6 / 0.53 / 0.27, caps 3 / 3 / 1 / 0:
    # floors 1 / 1 / 0 / 0, remainders .6 .6 .53 -> Alpha, Beta: 2 / 2 / 0 / 0.
    assert sel.quotas == {"Alpha": (2, 2), "Beta": (2, 2), "Gamma": (0, 0), UNKNOWN_SECTOR: (0, 0)}
    assert sel.longs == ("A1", "A2", "B1", "B2")
    assert sel.shorts == ("A5", "A6", "B5", "B6")
    assert sel.entered == frozenset(sel.longs + sel.shorts)
    assert sel.kept == frozenset() and dict(sel.exited) == {}
    assert sel.counts == {"Alpha": (2, 2), "Beta": (2, 2), "Gamma": (0, 0), UNKNOWN_SECTOR: (0, 0)}
    assert sel.traded == 8


def test_names_without_a_sector_form_their_own_group() -> None:
    scores = {f"U{i}": float(i) - 2.5 for i in range(6)}
    sectors = _sectors(dict.fromkeys(scores))
    sel = select_book(_scored(scores), sectors, _book({}), _settings(n_long=2, n_short=2))
    assert sel.quotas == {UNKNOWN_SECTOR: (2, 2)}
    assert sel.longs == ("U4", "U5") and sel.shorts == ("U0", "U1")


def test_unbalanced_ranks_the_whole_cross_section() -> None:
    sel = select_book(
        _scored(SCORES), SECTORS, _book({}), _settings(n_long=3, n_short=2, sector_balanced=False)
    )
    assert sel.longs == ("A1", "A2", "B1")
    assert sel.shorts == ("A6", "B6")
    assert set(sel.quotas) == {"all"}


def test_ties_break_by_ticker() -> None:
    scores = {"Z1": 1.0, "Y1": 1.0, "X1": -1.0, "W1": -1.0}
    sectors = _sectors(dict.fromkeys(scores, "S"))
    sel = select_book(_scored(scores), sectors, _book({}), _settings(n_long=1, n_short=1))
    assert sel.longs == ("Y1",)  # Y1 < Z1
    assert sel.shorts == ("W1",)  # W1 < X1


def test_no_edge_no_view() -> None:
    # A top name with a zero or wrong-signed expected return, or no confidence, is skipped:
    # the slot stays empty rather than going to a name ranked outside the quota.
    rows = {
        "A1": (2.0, 0.0, 0.5),  # no edge
        "A2": (1.0, 0.05, 0.0),  # no confidence
        "A3": (0.5, 0.02, 0.5),
        "A4": (-0.5, -0.02, 0.5),
        "A5": (-1.0, 0.01, 0.5),  # wrong sign for a short
        "A6": (-2.0, -0.10, 0.5),
    }
    sectors = _sectors(dict.fromkeys(rows, "Alpha"))
    sel = select_book(_alpha(rows), sectors, _book({}), _settings(n_long=3, n_short=3))
    assert sel.quotas == {"Alpha": (3, 3)}
    assert sel.longs == ("A3",)
    assert sel.shorts == ("A4", "A6")


def test_signal_off_holds_nothing_and_exits_everything() -> None:
    rows = {s: (z, 0.0, 0.0) for s, z in SCORES.items()}
    book = _book({"A1": 0.01, "A6": -0.01})
    sel = select_book(_alpha(rows), SECTORS, book, _settings(n_long=4, n_short=4))
    assert sel.longs == () and sel.shorts == ()
    assert dict(sel.exited) == {"A1": ExitReason.NO_EDGE, "A6": ExitReason.NO_EDGE}


def test_hold_band_keeps_a_held_name_inside_the_buffer() -> None:
    # Alpha quota 2 per side; band 0.5 -> buffer ceil(1) = 1: a held long ranked 3rd stays.
    book = _book({"A3": 0.01, "A4": -0.01})
    sel = select_book(_scored(SCORES), SECTORS, book, _settings(n_long=4, n_short=4))
    assert "A3" in sel.longs and "A3" in sel.kept
    assert "A4" in sel.shorts and "A4" in sel.kept  # 3rd from the bottom
    # The kept name takes one of Alpha's two slots: only the best non-held name enters.
    assert [s for s in sel.longs if s.startswith("A")] == ["A1", "A3"]
    assert [s for s in sel.shorts if s.startswith("A")] == ["A4", "A6"]
    assert dict(sel.exited) == {}


def test_hold_band_drops_a_held_name_beyond_the_buffer() -> None:
    scores = {f"A{i}": 6.0 - i for i in range(1, 11)}  # A1 best ... A10 worst
    sectors = _sectors(dict.fromkeys(scores, "Alpha"))
    # quota 2 longs (n_long 2), band 0.5 -> buffer 1 -> held longs stay up to rank 3.
    book = _book({"A3": 0.01, "A4": 0.01})
    sel = select_book(_scored(scores), sectors, book, _settings(n_long=2, n_short=1))
    assert sel.longs == ("A1", "A3")
    assert dict(sel.exited) == {"A4": ExitReason.OUT_OF_BAND}


def test_hold_band_zero_is_no_buffer() -> None:
    book = _book({"A3": 0.01})
    sel = select_book(_scored(SCORES), SECTORS, book, _settings(n_long=4, n_short=4, hold_band=0))
    assert "A3" not in sel.longs
    assert dict(sel.exited) == {"A3": ExitReason.OUT_OF_BAND}


def test_a_wide_band_keeps_more() -> None:
    scores = {f"A{i}": 6.0 - i for i in range(1, 11)}
    sectors = _sectors(dict.fromkeys(scores, "Alpha"))
    book = _book({"A4": 0.01, "A5": 0.01})  # ranks 4 and 5, both with a positive return
    narrow = select_book(_scored(scores), sectors, book, _settings(n_long=2, n_short=1))
    wide = select_book(
        _scored(scores), sectors, book, _settings(n_long=2, n_short=1, hold_band=1.5)
    )
    assert "A4" not in narrow.longs and "A5" not in narrow.longs  # buffer 1: rank <= 3
    assert {"A4", "A5"} <= set(wide.longs)  # buffer ceil(3) = 3: rank <= 5
    assert wide.longs == ("A4", "A5")  # both slots taken by kept names: nothing enters


def test_held_name_with_a_flipped_or_zero_return_exits() -> None:
    rows = {s: (z, 0.05 * z, 0.5) for s, z in SCORES.items()}
    rows["A2"] = (1.0, 0.0, 0.5)  # still ranked 2nd but no edge
    book = _book({"A2": 0.01, "B2": -0.01})  # B2 held short, but its return is positive
    sel = select_book(_alpha(rows), SECTORS, book, _settings(n_long=4, n_short=4))
    assert "A2" not in sel.longs
    assert dict(sel.exited)["A2"] == ExitReason.NO_EDGE
    # B2 ranks 2nd long in Beta: it flips to a long view, not an exit.
    assert "B2" in sel.longs and "B2" in sel.entered and "B2" not in sel.exited


def test_an_unscored_held_name_exits() -> None:
    book = _book({"ZZZ": 0.01, "A1": 0.01})
    sel = select_book(_scored(SCORES), SECTORS, book, _settings(n_long=4, n_short=4))
    assert dict(sel.exited) == {"ZZZ": ExitReason.NOT_SCORED}
    assert "A1" in sel.kept


def test_kept_names_beyond_the_side_cap_are_trimmed_worst_first() -> None:
    # One sector, quota 2 longs, band 2 -> buffer 4: four held names at ranks 3-6 all stay
    # in the band, but the side holds 2: the two nearest the quota are kept.
    scores = {f"A{i}": 7.0 - i for i in range(1, 13)}
    sectors = _sectors(dict.fromkeys(scores, "Alpha"))
    book = _book({"A3": 0.01, "A4": 0.01, "A5": 0.01, "A6": 0.01})
    sel = select_book(_scored(scores), sectors, book, _settings(n_long=2, n_short=1, hold_band=2.0))
    assert sel.longs == ("A3", "A4")
    assert dict(sel.exited) == {"A5": ExitReason.TRIMMED, "A6": ExitReason.TRIMMED}


def test_kept_names_over_a_sector_quota_stop_new_entries_there() -> None:
    # Alpha quota 2 longs; three held longs inside the buffer (ranks 1-3) with n_long 4 and
    # Beta's quota 2: Alpha keeps 3 (one over its quota), the side holds at most 4, so only
    # one Beta name enters.
    book = _book({"A1": 0.01, "A2": 0.01, "A3": 0.01})
    sel = select_book(_scored(SCORES), SECTORS, book, _settings(n_long=4, n_short=4))
    assert [s for s in sel.longs if s.startswith("A")] == ["A1", "A2", "A3"]
    assert [s for s in sel.longs if s.startswith("B")] == ["B1"]
    assert len(sel.longs) == 4


def test_selection_refuses_a_bad_alpha_frame() -> None:
    bad = _scored(SCORES).drop(columns="confidence")
    with pytest.raises(ValueError, match="columns"):
        select_book(bad, SECTORS, _book({}), _settings())


def test_selection_is_a_frozen_value() -> None:
    sel = select_book(_scored(SCORES), SECTORS, _book({}), _settings(n_long=2, n_short=2))
    assert isinstance(sel, Selection)
    with pytest.raises(AttributeError):
        sel.longs = ()  # type: ignore[misc]
    with pytest.raises(TypeError):
        sel.exited["X"] = ExitReason.NO_EDGE  # type: ignore[index]


@given(
    data=st.lists(
        st.tuples(st.floats(-3, 3), st.integers(0, 3), st.integers(-1, 1)),
        min_size=1,
        max_size=40,
    ),
    n_long=st.integers(1, 10),
    n_short=st.integers(1, 10),
    band=st.sampled_from([0.0, 0.5, 1.0, 2.0]),
    balanced=st.booleans(),
)
@settings(max_examples=150, deadline=None)
def test_selection_property(
    data: list[tuple[float, int, int]], n_long: int, n_short: int, band: float, balanced: bool
) -> None:
    names = [f"N{i:02d}" for i in range(len(data))]
    scores = {s: z for s, (z, _, _) in zip(names, data, strict=True)}
    sectors = _sectors(
        {s: (None if g == 3 else f"S{g}") for s, (_, g, _) in zip(names, data, strict=True)}
    )
    held = {s: 0.01 * h for s, (_, _, h) in zip(names, data, strict=True) if h != 0}
    cfg = _settings(n_long=n_long, n_short=n_short, hold_band=band, sector_balanced=balanced)
    sel = select_book(_scored(scores), sectors, _book(held), cfg)
    assert len(sel.longs) <= n_long and len(sel.shorts) <= n_short
    assert not set(sel.longs) & set(sel.shorts)
    assert all(scores[s] > 0 for s in sel.longs) and all(scores[s] < 0 for s in sel.shorts)
    selected = set(sel.longs) | set(sel.shorts)
    assert set(sel.exited) == set(held) - selected
    assert sel.kept <= set(held) and sel.kept <= selected
    assert sel.entered == selected - sel.kept
    assert list(sel.longs) == sorted(sel.longs) and list(sel.shorts) == sorted(sel.shorts)


# --- acceptance: the hold band reduces turnover ---------------------------------------------------


def _turnover(band: float, *, weeks: int = 30, seed: int = 39) -> int:
    """Names traded (entered + exited) over `weeks` weekly selections of a stable signal plus
    noise (the same seed for every band)."""
    rng = np.random.default_rng(seed)
    names = [f"S{i:03d}" for i in range(200)]
    sectors = _sectors({s: f"G{i % 5}" for i, s in enumerate(names)})
    stable = rng.standard_normal(len(names))
    noise = rng.standard_normal((weeks, len(names)))
    cfg = _settings(n_long=20, n_short=20, hold_band=band)
    book = _book({})
    traded = 0
    for w in range(weeks):
        z = stable + 0.8 * noise[w]
        z = (z - z.mean()) / z.std()
        sel = select_book(_scored(dict(zip(names, z, strict=True))), sectors, book, cfg)
        traded += sel.traded
        book = _book({**dict.fromkeys(sel.longs, 0.01), **dict.fromkeys(sel.shorts, -0.01)})
    return traded


def test_hold_band_reduces_turnover() -> None:
    without, with_band = _turnover(0.0), _turnover(0.5)
    assert with_band < without
    # The same seed gives the same counts (deterministic).
    assert _turnover(0.5) == with_band
    # A wider band trades less again.
    assert _turnover(1.0) < with_band
