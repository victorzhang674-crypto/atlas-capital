"""Stage 33 Task 6: the macro tools are point in time. The dirty lake holds rows known only
after the cutoff (later FRED values and a revision, bars, an article, an unscheduled meeting);
the tools' evidence on it must equal the clean lake's, item by item, and every item must be
known before the cutoff."""

from datetime import date

import pytest
from macro_world import AS_OF, CUTOFF, MacroWorld

from atlas.agents.tools import macro_tools as mt
from atlas.quant.regime import RegimeState

REGIME = RegimeState(
    as_of=AS_OF,
    data_date=date(2020, 3, 13),
    vol_regime="CRISIS",
    trend_regime="DOWN",
    hmm_probs=None,
    hmm_labels=(),
    macro_quadrant=None,
    stress_flag=True,
    risk_scalar=0.25,
)


def test_the_dirty_lake_gives_exactly_the_clean_evidence(mworld: MacroWorld) -> None:
    clean = mt.prefetch(mworld.view("clean"), REGIME)
    dirty = mt.prefetch(mworld.view("dirty"), REGIME)
    assert [e.id for e in dirty] == [e.id for e in clean]
    for a, b in zip(clean, dirty, strict=True):
        assert a == b, a.id


@pytest.mark.parametrize(
    ("tool", "arg"),
    [
        (mt.macro_dashboard, ["CPIAUCSL", "DGS10", "PAYEMS", "ICSA"]),
        (mt.market_news, 14),
        (mt.cross_asset_moves, ["SPY", "TLT"]),
        (mt.event_calendar, 60),
    ],
)
def test_the_tools_arguments_never_reach_past_the_cutoff(
    mworld: MacroWorld, tool: object, arg: object
) -> None:
    clean = tool(mworld.view("clean"), arg)  # type: ignore[operator]
    dirty = tool(mworld.view("dirty"), arg)  # type: ignore[operator]
    assert dirty == clean


def test_every_item_is_known_before_the_cutoff(mworld: MacroWorld) -> None:
    for item in mt.prefetch(mworld.view("dirty"), REGIME):
        assert item.as_of < CUTOFF, item.id


def test_the_later_rows_do_show_later(mworld: MacroWorld) -> None:
    """The dirty rows are real: a week later they change the evidence (not a vacuous test)."""
    day = date(2020, 3, 23)
    later = REGIME.model_copy(update={"as_of": day, "data_date": date(2020, 3, 20)})
    clean = {e.id: e.text for e in mt.prefetch(mworld.view("clean", day), later)}
    dirty = {e.id: e.text for e in mt.prefetch(mworld.view("dirty", day), later)}
    news = [e.id for e in mt.market_news(mworld.view("dirty", day), 14)]
    assert "news:m5" in news
    assert "news:m5" not in [e.id for e in mt.market_news(mworld.view("clean", day), 14)]
    assert dirty[f"xasset:SPY:{day}"] != clean[f"xasset:SPY:{day}"]
    assert "evt:macro:fomc-2020-03-23" in dirty and "evt:macro:fomc-2020-03-23" not in clean
    assert dirty[f"macro:DGS10:{day}"] != clean[f"macro:DGS10:{day}"]
