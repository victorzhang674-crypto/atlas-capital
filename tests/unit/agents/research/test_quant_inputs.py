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


def test_round_trip_keeps_the_order_of_the_mappings(built: QuantInputs, tmp_path: Path) -> None:
    # Stage 36 part 7: the quant tool writes the weights (and the missing pieces) into the
    # prompt in mapping order, so a replay from saved inputs must see the order the day's
    # build had, not sorted keys (else the recorded request differs from the production one).
    assert list(built.weights) == ["momentum", "reversal", "low_vol"]  # not sorted
    assert built.risk_model is not None
    dropped = {"ZZZ": "cap", "AAA": "history", DROPPED: DROPPED_REASON}
    rm = replace(built.risk_model, dropped=dropped)
    missing = {"pairs": "z", "factor_returns": "y"}
    odd = replace(built, risk_model=rm, missing=missing)
    odd.save(tmp_path / "o")
    back = QuantInputs.read(tmp_path / "o")
    assert list(back.weights) == list(built.weights)
    assert list(back.missing) == list(missing)
    assert back.risk_model is not None and list(back.risk_model.dropped) == list(dropped)


def test_read_accepts_the_object_form_of_earlier_fixtures(
    built: QuantInputs, tmp_path: Path
) -> None:
    # fixtures saved before Stage 36 part 7 (the AAPL one) hold JSON objects, keys sorted
    import json

    built.save(tmp_path / "q")
    meta_path = tmp_path / "q" / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["weights"] = dict(sorted(dict(meta["weights"]).items()))
    meta["missing"] = dict(meta["missing"])
    meta["risk_model"]["dropped"] = dict(meta["risk_model"]["dropped"])
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")
    back = QuantInputs.read(tmp_path / "q")
    assert list(back.weights) == sorted(built.weights)
    assert back.weights == built.weights and back.missing == built.missing
    assert back.risk_model is not None and built.risk_model is not None
    assert dict(back.risk_model.dropped) == dict(built.risk_model.dropped)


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


# --- edges found by mutation testing (audit, Task 9) --------------------------------------------


def test_save_creates_nested_folders_and_replaces_files(built: QuantInputs, tmp_path: Path) -> None:
    folder = tmp_path / "a" / "b" / "q"
    built.save(folder)
    built.save(folder)  # a second save into the same folder replaces the files
    assert QuantInputs.read(folder).as_of == built.as_of


def test_meta_json_is_stable_for_committed_fixtures(built: QuantInputs, tmp_path: Path) -> None:
    """Sorted keys, two-space indent and a final newline: a re-recorded fixture gives a small,
    stable diff."""
    import json

    built.save(tmp_path / "q")
    text = (tmp_path / "q" / "meta.json").read_text()
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True) + "\n"


def test_risk_model_adjustments_round_trip(built: QuantInputs, tmp_path: Path) -> None:
    assert built.risk_model is not None
    adjusted = replace(built, risk_model=replace(built.risk_model, adjustments=("floored",)))
    adjusted.save(tmp_path / "q")
    back = QuantInputs.read(tmp_path / "q").risk_model
    assert back is not None and back.adjustments == ("floored",)


def _two_components() -> MultiFactorModel:
    """A model whose config differs from the view's: low_vol dropped, both weights 1.0."""
    base = CONFIG.quant.alpha.multifactor
    comps = {
        name: comp.model_copy(update={"weight": 1.0})
        for name, comp in base.components.items()
        if name != "low_vol"
    }
    return MultiFactorModel(config=base.model_copy(update={"components": comps}))


def test_the_model_s_own_config_drives_the_alpha_part(qworld: QuantWorld) -> None:
    model = _two_components()
    for got in (
        build_quant_inputs(qworld.view(), model=model, compute_pairs=False),
        load_quant_inputs(qworld.clean, qworld.view(), model=model, compute_pairs=False),
    ):
        assert list(got.components.columns) == ["momentum", "reversal"]
        assert got.weights == {"momentum": 1.0, "reversal": 1.0}
        pd.testing.assert_frame_equal(got.multifactor, model.predict(qworld.view()))
        both = got.components.notna().all(axis=1)
        assert both.any() and (got.coverage[both] == 1.0).all()


def test_the_no_scored_member_reason_in_full(qworld: QuantWorld) -> None:
    cfg = CONFIG.quant.alpha.multifactor.model_copy(update={"min_names": 500})
    got = build_quant_inputs(qworld.view(), model=MultiFactorModel(config=cfg), compute_pairs=False)
    assert got.missing["multifactor"] == (
        "no member of sp500 could be scored at 2024-03-01 (fewer than 500 names with components "
        "covering 0.6 of the weight)"
    )


def test_the_caller_s_reasons_reach_missing(qworld: QuantWorld) -> None:
    reasons = {"risk_model": "r", "factor_returns": "f", "pairs": "p"}
    got = build_quant_inputs(qworld.view(), compute_pairs=False, reasons=reasons)
    assert got.missing == reasons


def test_load_without_pairs_says_why(qworld: QuantWorld) -> None:
    got = load_quant_inputs(qworld.clean, qworld.view(), compute_pairs=False)
    assert got.pairs is None
    assert got.missing == {"pairs": "not computed (agents.quant.compute_pairs: false)"}


def test_load_reads_only_rows_of_the_view_s_risk_model_settings(qworld: QuantWorld) -> None:
    """The store holds rows of the world's settings; a view whose risk-model settings differ
    (another config hash) knows no stored model or returns, and `missing` says so."""
    rm = CONFIG.quant.risk_model.model_copy(update={"max_condition": 2.0e5})
    other = CONFIG.model_copy(update={"quant": CONFIG.quant.model_copy(update={"risk_model": rm})})
    got = load_quant_inputs(qworld.clean, qworld.view(config=other), compute_pairs=False)
    assert got.risk_model is None and got.factor_returns is None
    assert got.missing == {
        "risk_model": "no stored risk model is known at the decision of 2024-03-01",
        "factor_returns": "no stored factor returns are known at the decision of 2024-03-01",
        "pairs": "not computed (agents.quant.compute_pairs: false)",
    }


def test_load_hands_the_factor_cache_to_the_build(
    qworld: QuantWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The style scores come from the lake's Stage 16 factor cache when `use_factor_cache`
    (the default): `component_frame` gets a `FactorStore` of `lake` and the view's settings
    (Stage 22 tests that the cache gives the computed numbers; this world's components are
    price features, so the cache is never read here)."""
    import atlas.quant.agent_inputs as module
    from atlas.quant.factors import FactorStore
    from atlas.quant.factors.fundamental import factor_config_hash

    seen: list[object] = []
    real = module.component_frame

    def spy(view, *, config, factor_store=None):  # type: ignore[no-untyped-def]
        seen.append(factor_store)
        return real(view, config=config, factor_store=factor_store)

    monkeypatch.setattr(module, "component_frame", spy)
    # factor settings unlike the defaults, so the store must carry the view's own settings
    factors = CONFIG.quant.factors.model_copy(update={"min_names": 7})
    other = CONFIG.model_copy(
        update={"quant": CONFIG.quant.model_copy(update={"factors": factors})}
    )
    assert factor_config_hash(other) != factor_config_hash(AtlasConfig())
    view = qworld.view(config=other)
    load_quant_inputs(qworld.clean, view, compute_pairs=False)
    load_quant_inputs(qworld.clean, view, compute_pairs=False, use_factor_cache=False)
    store, none = seen
    assert isinstance(store, FactorStore) and none is None
    assert store.lake is qworld.clean
    assert store.config_hash == factor_config_hash(other)


def test_ic_weights_are_read_at_the_view_s_day(qworld: QuantWorld) -> None:
    """With IC weighting (the main lake's AAPL run used IC weights), the weights come from the
    ICs known at the view's day: six monthly ICs that favour reversal only."""
    from quant_world import CAL

    cfg = CONFIG.quant.alpha.multifactor.model_copy(update={"weighting": "ic", "ic_min_obs": 3})
    day = qworld.view().day
    dates = [CAL.offset(day, -21 * k - 22) for k in range(6, 0, -1)]
    hist = pd.DataFrame(
        {"momentum": -0.05, "reversal": 0.04, "low_vol": 0.0},
        index=pd.DatetimeIndex(dates, name="date"),
    )
    model = MultiFactorModel(config=cfg, ic_history=hist)
    got = build_quant_inputs(qworld.view(), model=model, compute_pairs=False)
    assert got.weight_source == "ic"
    assert got.weights == model.weights(qworld.view())[0]
    assert got.weights["reversal"] > 0 and got.weights["momentum"] == 0.0
    pd.testing.assert_frame_equal(got.multifactor, model.predict(qworld.view()))
