"""The quant layer's numbers for one decision day, as the quant analyst reads them (Stage 34).

The quant analyst explains what the deterministic models say about a name; the models are
universe-wide (a name's alpha percentile, its momentum decile and its pairs need the whole
cross-section), so their output is computed **once per decision day** and shared by every
symbol's run. `QuantInputs` holds it:

- `multifactor`: the Stage 22 multi-factor alpha frame of the universe members at the as-of
  (`score` = composite z, `exp_return_ann` = expected annualised residual return, fraction,
  `confidence`); `components` (members x components, cleaned z-scores, NaN = no value),
  `coverage` (each member's share of the absolute composite weight with a component value),
  the composite `weights` and their `weight_source` (`fixed` or `ic`), the model's `horizon`
  (sessions) and `universe`;
- `risk_model`: the Stage 19 `RiskModel` known at the decision (its `as_of` is its data date,
  before the decision day), or `None`;
- `factor_returns`: the Stage 19 daily factor returns known at the decision (sessions x
  factors, every session before the decision day), or `None`;
- `pairs`: the Stage 23 `PairsSnapshot.table` (one row per selected pair, `SNAPSHOT_COLUMNS`),
  or `None`;
- `missing`: each piece that is `None` or empty -> why.

`build_quant_inputs(view, ...)` computes the alpha part and the pairs from the view (point in
time) and keeps the pieces it is given. `load_quant_inputs(lake, view, ...)` reads the risk
model and the factor returns from the Stage 19 store (`RiskModelStore`, point in time by the
decision as-of) and the Stage 16 factor cache, then builds: it is for deterministic callers
(the fund graph, the CLI, the recorded fixture), never for agent code, which reads only through
`DataView`. `save` / `QuantInputs.read` write and read the bundle as parquet and JSON; the
mappings the quant tool prints in order (`weights`, `missing`, the risk model's `dropped`) are
stored as `[key, value]` pairs, so a replay from saved inputs gives the prompt of the day's build.

PEAD is read per name by the analyst's tool (`atlas.quant.alpha.latest_reaction`), so it is not
part of the bundle.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import pandas as pd

from atlas.core.errors import ConfigError, DataError, LookAheadError
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.quant.alpha.multifactor import MultiFactorModel, combine, component_frame
from atlas.quant.factors.store import FactorStore
from atlas.quant.risk_model.factor_model import RiskModel
from atlas.quant.risk_model.store import RiskModelStore
from atlas.quant.statarb.signals import SNAPSHOT_COLUMNS, pairs_snapshot

PIECES = ("multifactor", "risk_model", "factor_returns", "pairs")
"""The pieces of a `QuantInputs` that `missing` may name."""

_FILES = {
    "multifactor": "multifactor.parquet",
    "components": "components.parquet",
    "coverage": "coverage.parquet",
    "exposures": "risk_exposures.parquet",
    "factor_cov": "risk_factor_cov.parquet",
    "specific_var": "risk_specific_var.parquet",
    "factor_returns": "factor_returns.parquet",
    "pairs": "pairs.parquet",
}
META = "meta.json"


def _pairs(mapping: Mapping[str, Any]) -> list[list[Any]]:
    """`mapping` as `[key, value]` pairs: JSON with sorted keys keeps a list's order, so the
    order the quant tool prints (`weights`, `missing`, `dropped`) survives `save` / `read`."""
    return [[key, value] for key, value in mapping.items()]


def _mapping(stored: Any) -> dict[str, Any]:
    """A mapping `save` wrote: `[key, value]` pairs in order, or (fixtures saved before Stage 36
    part 7) a JSON object, whose keys are then in sorted order."""
    items = stored.items() if isinstance(stored, dict) else stored
    return {str(key): value for key, value in items}


def _read(path: Path) -> pd.DataFrame:
    """A parquet frame with its string index back as `object`, as the models build it (pandas 3
    reads a string index back as `StringDtype`)."""
    frame = pd.read_parquet(path)
    if pd.api.types.is_string_dtype(frame.index.dtype) and frame.index.dtype != object:
        frame.index = frame.index.astype(object)
    return frame


def _frozen_map[V](values: Mapping[str, V]) -> Mapping[str, V]:
    return MappingProxyType(dict(values))


@dataclass(frozen=True, eq=False)
class QuantInputs:
    """The quant layer's numbers at decision day `as_of` (module docstring). Read-only by
    convention: the frames are the caller's; nothing here mutates them."""

    as_of: date
    multifactor: pd.DataFrame
    components: pd.DataFrame
    coverage: pd.Series
    weights: Mapping[str, float]
    weight_source: str
    horizon: int
    universe: str
    risk_model: RiskModel | None = None
    factor_returns: pd.DataFrame | None = None
    pairs: pd.DataFrame | None = None
    missing: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "weights", _frozen_map(self.weights))
        object.__setattr__(self, "missing", _frozen_map(self.missing))
        unknown = set(self.missing) - set(PIECES)
        if unknown:
            raise ValueError(f"missing names unknown pieces: {sorted(unknown)}")
        if self.risk_model is not None and self.risk_model.as_of >= self.as_of:
            raise LookAheadError(
                f"risk model of {self.risk_model.as_of} is not known at the decision of "
                f"{self.as_of} (its data date must be before the decision day)"
            )
        if self.factor_returns is not None and not self.factor_returns.empty:
            last = pd.Timestamp(self.factor_returns.index.max()).date()
            if last >= self.as_of:
                raise LookAheadError(
                    f"factor returns of {last} are not known at the decision of {self.as_of}"
                )
        if self.pairs is not None:
            absent = [c for c in SNAPSHOT_COLUMNS if c not in self.pairs.columns]
            if absent:
                raise ValueError(f"pairs table lacks columns {absent}")

    def check_day(self, day: date) -> None:
        """`ConfigError` unless these are the inputs of decision day `day`."""
        if self.as_of != day:
            raise ConfigError(
                f"quant inputs are of {self.as_of.isoformat()}, not of the decision day "
                f"{day.isoformat()}"
            )

    # --- persistence -----------------------------------------------------------------------

    def save(self, folder: Path) -> None:
        """Write the bundle into `folder` (created; files replaced): parquet frames and
        `meta.json`."""
        folder.mkdir(parents=True, exist_ok=True)
        self.multifactor.to_parquet(folder / _FILES["multifactor"])
        self.components.to_parquet(folder / _FILES["components"])
        self.coverage.rename("coverage").to_frame().to_parquet(folder / _FILES["coverage"])
        risk: dict[str, Any] | None = None
        if self.risk_model is not None:
            rm = self.risk_model
            rm.exposures.to_parquet(folder / _FILES["exposures"])
            rm.factor_cov.to_parquet(folder / _FILES["factor_cov"])
            rm.specific_var.rename("specific_var").to_frame().to_parquet(
                folder / _FILES["specific_var"]
            )
            risk = {
                "as_of": rm.as_of.isoformat(),
                "dropped": _pairs(rm.dropped),
                "adjustments": list(rm.adjustments),
                "n_days": rm.n_days,
                "etfs": list(rm.etfs),
            }
        if self.factor_returns is not None:
            self.factor_returns.to_parquet(folder / _FILES["factor_returns"])
        if self.pairs is not None:
            self.pairs.to_parquet(folder / _FILES["pairs"])
        meta = {
            "as_of": self.as_of.isoformat(),
            "weights": _pairs(self.weights),
            "weight_source": self.weight_source,
            "horizon": self.horizon,
            "universe": self.universe,
            "missing": _pairs(self.missing),
            "risk_model": risk,
            "factor_returns": self.factor_returns is not None,
            "pairs": self.pairs is not None,
        }
        (folder / META).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")

    @classmethod
    def read(cls, folder: Path) -> "QuantInputs":
        """The bundle `save` wrote into `folder`."""
        meta = json.loads((folder / META).read_text())
        risk_model = None
        if meta["risk_model"] is not None:
            rm = meta["risk_model"]
            x = _read(folder / _FILES["exposures"])
            f = _read(folder / _FILES["factor_cov"]).reindex(index=x.columns, columns=x.columns)
            d = _read(folder / _FILES["specific_var"])["specific_var"].reindex(x.index)
            risk_model = RiskModel(
                as_of=date.fromisoformat(rm["as_of"]),
                symbols=tuple(map(str, x.index)),
                factors=tuple(map(str, x.columns)),
                x=x.to_numpy(dtype="float64"),
                f=f.to_numpy(dtype="float64"),
                d=d.to_numpy(dtype="float64"),
                dropped=_mapping(rm["dropped"]),
                adjustments=tuple(rm["adjustments"]),
                n_days=int(rm["n_days"]),
                etfs=tuple(rm["etfs"]),
            )
        factor_returns = (
            _read(folder / _FILES["factor_returns"]) if meta["factor_returns"] else None
        )
        pairs = _read(folder / _FILES["pairs"]) if meta["pairs"] else None
        return cls(
            as_of=date.fromisoformat(meta["as_of"]),
            multifactor=_read(folder / _FILES["multifactor"]),
            components=_read(folder / _FILES["components"]),
            coverage=_read(folder / _FILES["coverage"])["coverage"],
            weights={k: float(v) for k, v in _mapping(meta["weights"]).items()},
            weight_source=str(meta["weight_source"]),
            horizon=int(meta["horizon"]),
            universe=str(meta["universe"]),
            risk_model=risk_model,
            factor_returns=factor_returns,
            pairs=pairs,
            missing=_mapping(meta["missing"]),
        )


def build_quant_inputs(
    view: DataView,
    *,
    model: MultiFactorModel | None = None,
    risk_model: RiskModel | None = None,
    factor_returns: pd.DataFrame | None = None,
    pairs: pd.DataFrame | None = None,
    factor_store: FactorStore | None = None,
    compute_pairs: bool | None = None,
    reasons: Mapping[str, str] | None = None,
) -> QuantInputs:
    """The `QuantInputs` of `view`'s decision (module docstring). The multi-factor part is
    computed from the view with `model` (default `MultiFactorModel()`, optionally reading the
    style scores from `factor_store`); `risk_model`, `factor_returns` and `pairs` (a
    `PairsSnapshot.table`) are kept as given. Without `pairs`, the snapshot is computed from
    the view when `compute_pairs` (default `agents.quant.compute_pairs`) is true; a
    `DataError` from it is recorded in `missing`. `reasons` gives the `missing` text of a piece
    the caller could not supply (default: "not supplied"). A risk model or factor return not
    known at the decision raises `LookAheadError`."""
    mf = model if model is not None else MultiFactorModel()
    cfg = mf.config or view.config.quant.alpha.multifactor
    panel = component_frame(view, config=cfg, factor_store=factor_store)
    frame = mf.predict_components(view, panel)
    weights, source = mf.weights(view, cfg)
    if panel.values.empty or not any(w != 0 for w in weights.values()):
        coverage = pd.Series(np.nan, index=panel.values.index, dtype="float64")
    else:
        coverage = combine(
            panel.values,
            panel.sectors,
            weights,
            min_coverage=cfg.min_coverage,
            min_names=cfg.min_names,
        ).coverage
    given = dict(reasons or {})
    missing: dict[str, str] = {}
    if frame.empty:
        missing["multifactor"] = (
            f"no member of {cfg.universe} could be scored at {view.day.isoformat()} "
            f"(fewer than {cfg.min_names} names with components covering {cfg.min_coverage:g} "
            "of the weight)"
        )
    if risk_model is None:
        missing["risk_model"] = given.get("risk_model", "not supplied")
    if factor_returns is None or factor_returns.empty:
        factor_returns = None
        missing["factor_returns"] = given.get("factor_returns", "not supplied")
    if pairs is None:
        wanted = view.config.agents.quant.compute_pairs if compute_pairs is None else compute_pairs
        if wanted:
            try:
                pairs = pairs_snapshot(view).table
            except DataError as exc:
                missing["pairs"] = f"the pairs snapshot could not be computed: {exc}"
        else:
            missing["pairs"] = given.get(
                "pairs", "not computed (agents.quant.compute_pairs: false)"
            )
    return QuantInputs(
        as_of=view.day,
        multifactor=frame,
        components=panel.values,
        coverage=coverage.astype("float64"),
        weights={k: float(w) for k, w in weights.items()},
        weight_source=source,
        horizon=cfg.horizon,
        universe=cfg.universe,
        risk_model=risk_model,
        factor_returns=factor_returns,
        pairs=pairs,
        missing=missing,
    )


def load_quant_inputs(
    lake: Lake,
    view: DataView,
    *,
    model: MultiFactorModel | None = None,
    compute_pairs: bool | None = None,
    use_factor_cache: bool = True,
) -> QuantInputs:
    """`build_quant_inputs` with the risk model and the factor returns read from the Stage 19
    store of `lake` at the view's decision as-of (`RiskModelStore`, point in time; only rows
    of the view's risk-model settings) and, when `use_factor_cache`, the style scores from the
    Stage 16 factor cache. For deterministic callers only (module docstring)."""
    store = RiskModelStore(lake, view.config)
    risk_model = store.read_snapshot(view.as_of)
    factor_returns = store.read_factor_returns(view.as_of)
    day = view.day.isoformat()
    reasons = {
        "risk_model": f"no stored risk model is known at the decision of {day}",
        "factor_returns": f"no stored factor returns are known at the decision of {day}",
    }
    factor_store = FactorStore(lake, view.config) if use_factor_cache else None
    return build_quant_inputs(
        view,
        model=model,
        risk_model=risk_model,
        factor_returns=factor_returns,
        factor_store=factor_store,
        compute_pairs=compute_pairs,
        reasons=reasons,
    )


__all__ = [
    "PIECES",
    "QuantInputs",
    "build_quant_inputs",
    "load_quant_inputs",
]
