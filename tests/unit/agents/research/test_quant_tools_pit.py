"""Stage 34 Task 4: the quant tools are point in time (D7). The dirty lake adds rows known only
after the decision (later bars, a later risk model and factor returns, a new UPP earnings
reaction); the evidence must equal the clean lake's, item for item, and every item must be
timed before the decision cutoff."""

import pytest
from quant_world import QuantWorld, pairs_table

from atlas.agents.tools import quant_tools as qt
from atlas.quant.agent_inputs import load_quant_inputs


@pytest.mark.parametrize("symbol", ["UPP", "DWN", "M01", "M05", "SPY"])
def test_dirty_lake_gives_the_clean_evidence(qworld: QuantWorld, symbol: str) -> None:
    got = {}
    for which, lake in (("clean", qworld.clean), ("dirty", qworld.dirty)):
        view = qworld.view(which)
        inputs = load_quant_inputs(lake, view, compute_pairs=False)
        inputs = type(inputs)(**{**inputs.__dict__, "pairs": pairs_table(), "missing": {}})
        items = qt.prefetch(view, inputs, symbol)
        assert all(item.as_of < view.as_of.cutoff for item in items)
        got[which] = [(item.id, item.text) for item in items]
    assert got["dirty"] == got["clean"]
