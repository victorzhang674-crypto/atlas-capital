"""Stage 34 Task 3: `QuantInputs`, the quant layer's numbers for one decision day."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from quant_world import (
    AS_OF,
    CONFIG,
    DROPPED,
    DROPPED_REASON,
    FACTOR_SESSIONS,
    LAST,
    MODEL_NAMES,
    QuantWorld,
    factor_returns,
    pairs_table,
    risk_model,
)

from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError, LookAheadError
from atlas.quant.agent_inputs import QuantInputs, build_quant_inputs, load_quant_inputs
from atlas.quant.alpha import MultiFactorModel
from atlas.quant.statarb import SNAPSHOT_COLUMNS


@pytest.fixture(scope="module")
def built(qworld: QuantWorld) -> QuantInputs:
    return load_quant_inputs(qworld.clean, qworld.view(), compute_pairs=False)


def test_alpha_part_equals_the_stage_22_model(qworld: QuantWorld, built: QuantInputs) -> None:
    expected = MultiFactorModel().predict(qworld.view())
    assert not expected.empty
    pd.testing.assert_frame_equal(built.multifactor, expected)
    assert built.as_of == AS_OF
    assert built.weights == {"momentum": 0.5, "reversal": 0.5, "low_vol": 0.0}
    assert built.weight_source == "fixed"
    assert built.horizon == 21 and built.universe == "sp500"
    assert set(built.components.columns) == {"momentum", "reversal", "low_vol"}
    # every member with both weighted components has full coverage
    full = built.components[["momentum", "reversal"]].notna().all(axis=1)
    assert (built.coverage[full] == 1.0).all()
    assert set(built.multifactor.index) <= set(built.coverage.index)


def test_load_reads_the_stored_risk_model_and_returns_point_in_time(built: QuantInputs) -> None:
    assert built.risk_model is not None
    assert built.risk_model.as_of == LAST  # not the 2024-01-31 one, not a later one
    assert built.risk_model.symbols == MODEL_NAMES
    assert dict(built.risk_model.dropped) == {DROPPED: DROPPED_REASON}
    np.testing.assert_allclose(built.risk_model.x, risk_model().x)
    assert built.factor_returns is not None
    assert len(built.factor_returns) == FACTOR_SESSIONS
    assert built.factor_returns.index.max() == pd.Timestamp(LAST)
    np.testing.assert_allclose(built.factor_returns.to_numpy(), factor_returns().to_numpy())
    assert built.pairs is None
    assert built.missing == {"pairs": "not computed (agents.quant.compute_pairs: false)"}


def test_dirty_lake_gives_the_clean_inputs(qworld: QuantWorld, built: QuantInputs) -> None:
    dirty = load_quant_inputs(qworld.dirty, qworld.view("dirty"), compute_pairs=False)
    pd.testing.assert_frame_equal(dirty.multifactor, built.multifactor)
    pd.testing.assert_frame_equal(dirty.components, built.components)
    assert dirty.risk_model is not None and dirty.risk_model.as_of == LAST
    assert dirty.factor_returns is not None
    pd.testing.assert_frame_equal(dirty.factor_returns, built.factor_returns)


def test_save_and_read_round_trip(built: QuantInputs, tmp_path: Path) -> None:
    full = replace(built, pairs=pairs_table(), missing={})
    full.save(tmp_path / "q")
    back = QuantInputs.read(tmp_path / "q")
    assert back.as_of == full.as_of and back.weights == full.weights
    assert (back.weight_source, back.horizon, back.universe) == ("fixed", 21, "sp500")
    pd.testing.assert_frame_equal(back.multifactor, full.multifactor)
    pd.testing.assert_frame_equal(back.components, full.components)
    pd.testing.assert_series_equal(back.coverage, full.coverage, check_names=False)
    assert back.risk_model is not None and full.risk_model is not None
    assert back.risk_model.as_of == full.risk_model.as_of
    assert back.risk_model.symbols == full.risk_model.symbols
    assert back.risk_model.factors == full.risk_model.factors
    np.testing.assert_array_equal(back.risk_model.x, full.risk_model.x)
    np.testing.assert_array_equal(back.risk_model.f, full.risk_model.f)
    np.testing.assert_array_equal(back.risk_model.d, full.risk_model.d)
    assert dict(back.risk_model.dropped) == dict(full.risk_model.dropped)
    assert back.risk_model.n_days == full.risk_model.n_days
    assert back.factor_returns is not None and full.factor_returns is not None
    # parquet keeps the dates but may change the datetime unit (s -> ms)
    assert list(back.factor_returns.index) == list(full.factor_returns.index)
    pd.testing.assert_frame_equal(
        back.factor_returns, full.factor_returns, check_freq=False, check_index_type=False
    )
    pd.testing.assert_frame_equal(back.pairs, full.pairs)
    assert back.missing == {}


def test_round_trip_without_the_optional_pieces(built: QuantInputs, tmp_path: Path) -> None:
    bare = replace(
        built,
        risk_model=None,
        factor_returns=None,
        missing={"risk_model": "x", "factor_returns": "y", "pairs": "z"},
    )
    bare.save(tmp_path / "b")
    back = QuantInputs.read(tmp_path / "b")
    assert back.risk_model is None and back.factor_returns is None and back.pairs is None
    assert back.missing == {"risk_model": "x", "factor_returns": "y", "pairs": "z"}


def test_build_without_stores_lists_the_missing_pieces(qworld: QuantWorld) -> None:
    got = build_quant_inputs(qworld.view(), compute_pairs=False)
    assert got.risk_model is None and got.factor_returns is None
    assert got.missing == {
        "risk_model": "not supplied",
        "factor_returns": "not supplied",
        "pairs": "not computed (agents.quant.compute_pairs: false)",
    }


def test_given_pieces_are_kept(qworld: QuantWorld) -> None:
    table = pairs_table()
    got = build_quant_inputs(
        qworld.view(), risk_model=risk_model(), factor_returns=factor_returns(), pairs=table
    )
    assert got.pairs is table
    assert got.risk_model is not None and got.missing == {}


def test_pairs_are_computed_from_the_view_by_default(qworld: QuantWorld) -> None:
    got = build_quant_inputs(qworld.view())
    assert got.pairs is not None
    assert list(got.pairs.columns) == list(SNAPSHOT_COLUMNS)
    assert "pairs" not in got.missing


def test_empty_factor_returns_count_as_missing(qworld: QuantWorld) -> None:
    got = build_quant_inputs(
        qworld.view(), factor_returns=factor_returns().iloc[:0], compute_pairs=False
    )
    assert got.factor_returns is None and got.missing["factor_returns"] == "not supplied"


def test_no_scored_member_is_missing(qworld: QuantWorld) -> None:
    cfg = CONFIG.quant.alpha.multifactor.model_copy(update={"min_names": 500})
    got = build_quant_inputs(qworld.view(), model=MultiFactorModel(config=cfg), compute_pairs=False)
    assert got.multifactor.empty
    assert got.missing["multifactor"].startswith("no member of sp500 could be scored at 2024-03-01")


def test_look_ahead_pieces_are_refused(qworld: QuantWorld) -> None:
    with pytest.raises(LookAheadError, match="risk model of 2024-03-01"):
        build_quant_inputs(qworld.view(), risk_model=risk_model(AS_OF), compute_pairs=False)
    with pytest.raises(LookAheadError, match="factor returns of 2024-03-01"):
        build_quant_inputs(qworld.view(), factor_returns=factor_returns(AS_OF), compute_pairs=False)


def test_check_day_and_bad_pieces(built: QuantInputs) -> None:
    built.check_day(AS_OF)
    with pytest.raises(ConfigError, match="of 2024-03-01, not of the decision day 2024-03-04"):
        built.check_day(date(2024, 3, 4))
    with pytest.raises(ValueError, match="unknown pieces"):
        replace(built, missing={"pead": "x"})
    with pytest.raises(ValueError, match="lacks columns"):
        replace(built, pairs=pairs_table().drop(columns=["z"]))


def test_mappings_are_read_only(built: QuantInputs) -> None:
    with pytest.raises(TypeError):
        built.weights["momentum"] = 1.0  # type: ignore[index]
    with pytest.raises(TypeError):
        built.missing["pairs"] = "x"  # type: ignore[index]


def _with_universe(path: tuple[str, ...]) -> AtlasConfig:
    """CONFIG with an index universe `unsynced` the lake holds no membership of (an index
    never synced), set as the `universe` at `path`."""
    data = CONFIG.model_dump(mode="json")
    data["data"]["universes"]["unsynced"] = {
        "description": "an index the lake has not synced",
        "index": "UNSYNCED",
        "tickers": [],
    }
    node = data
    for key in path:
        node = node[key]
    node["universe"] = "unsynced"
    return AtlasConfig.model_validate(data)


def test_a_day_before_any_membership_leaves_the_alpha_missing(qworld: QuantWorld) -> None:
    """The universe has no member yet (the world's membership starts 2010-01-04): no component
    panel, coverage unknown, the alpha piece missing with its reason; no error (audit
    coverage)."""
    got = build_quant_inputs(qworld.view(day=date(2009, 12, 31)), compute_pairs=False)
    assert got.components.empty and got.multifactor.empty and got.coverage.empty
    assert got.missing["multifactor"].startswith("no member of sp500 could be scored at 2009-12-31")


def test_an_unsynced_alpha_universe_is_a_data_error(qworld: QuantWorld) -> None:
    """A universe whose index the lake never synced is a configuration or data error, raised
    loudly to the deterministic caller rather than shown as a missing piece (audit
    coverage)."""
    cfg = _with_universe(("quant", "alpha", "multifactor"))
    with pytest.raises(DataError, match="no index_membership rows for UNSYNCED"):
        build_quant_inputs(qworld.view(config=cfg), compute_pairs=False)


def test_a_pairs_snapshot_error_is_recorded_as_missing(qworld: QuantWorld) -> None:
    """`pairs_snapshot` refuses a pairs universe whose index the lake never synced
    (`DataError`): the pairs piece is missing with that reason and the rest is built, since
    the pairs are optional to the analyst (audit coverage)."""
    cfg = _with_universe(("quant", "statarb"))
    got = build_quant_inputs(qworld.view(config=cfg))
    assert got.pairs is None
    assert got.missing["pairs"].startswith("the pairs snapshot could not be computed: ")
    assert "no index_membership rows for UNSYNCED" in got.missing["pairs"]
    assert not got.multifactor.empty
