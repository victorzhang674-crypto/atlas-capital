"""Stage 34 Task 4: the quant analyst's tools and the deterministic summary (D3, D4).

The world's numbers are hand-made, so the texts are checked against hand-computed values:
UPP's risk (daily): factor variance 2.8174e-4 (market 1e-4, Industrials 4e-5, momentum
2 x (2.5e-5 x 2 + 5e-6 x 1.1) = 1.11e-4, beta 1.1 x (1.6e-5 x 1.1 + 5e-6 x 2) = 3.036e-5, value,
quality and size 3.8e-7 together), specific 4e-4, total 6.8174e-4: annualised (x 252) 41.4%
total, 26.6% factor, 31.7% specific, factor share 41.3%; contributions momentum 16.3%, market
14.7%, Industrials 5.9% of the variance. UPP's PEAD: CAR +5%, 3 sessions old, decay 0.95,
score +0.95, drift +5.70% a year, confidence 0.95.
"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest
from quant_world import (
    AS_OF,
    CONFIG,
    FACTOR_SESSIONS,
    LAST,
    MODEL_NAMES,
    QuantWorld,
    factor_returns,
    pairs_table,
    window_end,
)

from atlas.agents.context import AgentContext
from atlas.agents.tools import quant_tools as qt
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types.research import Direction
from atlas.quant.agent_inputs import QuantInputs, load_quant_inputs

DAY = AS_OF.isoformat()


@pytest.fixture(scope="module")
def inputs(qworld: QuantWorld) -> QuantInputs:
    base = load_quant_inputs(qworld.clean, qworld.view(), compute_pairs=False)
    return replace(base, pairs=pairs_table(), missing={})


def handmade(inputs: QuantInputs, rows: dict[str, tuple[float, float, float]]) -> QuantInputs:
    """`inputs` with a hand-made multi-factor frame (symbol -> score, exp_return_ann,
    confidence)."""
    frame = pd.DataFrame.from_dict(
        rows, orient="index", columns=["score", "exp_return_ann", "confidence"]
    )
    frame.index.name = "symbol"
    return replace(inputs, multifactor=frame.sort_index())


def texts(items: list) -> dict[str, str]:
    return {item.id: item.text for item in items}


# --- get_alpha_scores ---------------------------------------------------------------------------


def test_multifactor_item_of_a_scored_name(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    items = qt.alpha_scores(view, inputs, "UPP")
    assert [i.id for i in items] == [f"qalpha:UPP:{DAY}:multifactor", f"qalpha:UPP:{DAY}:pead"]
    text = items[0].text
    row = inputs.multifactor.loc["UPP"]
    scored = inputs.multifactor["score"]
    rank = int((scored > row["score"]).sum()) + 1
    pct = scored.rank(pct=True)["UPP"] * 100
    comps = inputs.components.loc["UPP"]
    assert text == (
        f"Multi-factor alpha of UPP at the {DAY} decision (universe sp500, 21-session horizon): "
        f"composite z-score {row['score']:+.2f}, rank {rank} of {len(scored)} scored names "
        f"(percentile {pct:.1f}%), expected residual return {row['exp_return_ann'] * 100:+.2f}% "
        f"a year, confidence {row['confidence']:.2f} (components cover 100.0% of the weight). "
        "Weights (fixed): momentum 0.50, reversal 0.50, low_vol 0.00. Components (cleaned, "
        f"sector-neutral z-scores): momentum {comps['momentum']:+.2f}, reversal "
        f"{comps['reversal']:+.2f}, low_vol {comps['low_vol']:+.2f}. Pull of each weighted "
        "component on the composite (weight x z-score over the total weight of the components "
        "with a value, before the sector neutralisation and z-scoring): momentum "
        f"{0.5 * comps['momentum']:+.2f}, reversal {0.5 * comps['reversal']:+.2f}."
    )


def test_the_pull_leaves_out_a_component_without_a_value(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """Stage 16's `composite`: a missing component's weight is left out of the total, so with
    momentum missing the reversal z-score pulls with its full value (audit A2)."""
    comps = inputs.components.copy()
    comps.loc["UPP", "momentum"] = np.nan
    gap = replace(inputs, components=comps)
    text = qt.alpha_scores(qworld.view(), gap, "UPP")[0].text
    assert text.endswith(
        "with a value, before the sector neutralisation and z-scoring): reversal "
        f"{comps.loc['UPP', 'reversal']:+.2f}."
    )
    nothing = comps.copy()
    nothing.loc["UPP", ["momentum", "reversal"]] = np.nan
    bare = qt.alpha_scores(qworld.view(), replace(inputs, components=nothing), "UPP")[0].text
    assert bare.endswith("low_vol " + f"{comps.loc['UPP', 'low_vol']:+.2f}.")
    assert "Pull of each" not in bare


def test_multifactor_item_says_why_a_name_is_not_scored(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    view = qworld.view()
    spy = qt.alpha_scores(view, inputs, "SPY")[0].text
    assert spy == (
        f"Multi-factor alpha of SPY at the {DAY} decision (universe sp500, 21-session horizon): "
        "not scored: SPY is not a member of sp500 at the decision."
    )
    comps = inputs.components.copy()
    comps.loc["UPP", "momentum"] = np.nan
    low = replace(
        inputs,
        components=comps,
        coverage=inputs.coverage.copy().where(inputs.coverage.index != "UPP", 0.5),
        multifactor=inputs.multifactor.drop(index="UPP"),
    )
    text = qt.alpha_scores(view, low, "UPP")[0].text
    assert text.endswith(
        "not scored: its components cover 50.0% of the weight (60.0% needed). Components "
        f"(cleaned, sector-neutral z-scores): momentum n/a, reversal "
        f"{comps.loc['UPP', 'reversal']:+.2f}, low_vol {comps.loc['UPP', 'low_vol']:+.2f}."
    )
    novol = replace(inputs, multifactor=inputs.multifactor.drop(index="UPP"))
    full = inputs.components.loc["UPP"]
    assert qt.alpha_scores(view, novol, "UPP")[0].text.endswith(
        "not scored: no residual volatility is known to turn its score into a return. "
        f"Components (cleaned, sector-neutral z-scores): momentum {full['momentum']:+.2f}, "
        f"reversal {full['reversal']:+.2f}, low_vol {full['low_vol']:+.2f}."
    )
    gone = replace(
        inputs,
        multifactor=inputs.multifactor.iloc[:0],
        missing={"multifactor": "no member of sp500 could be scored"},
    )
    assert qt.alpha_scores(view, gone, "UPP")[0].text.endswith(
        "not scored: no member of sp500 could be scored."
    )


def test_pead_items(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    upp = qt.alpha_scores(view, inputs, "UPP")[1].text
    assert upp == (
        f"PEAD of UPP at the {DAY} decision (21-session horizon): latest earnings reaction "
        f"window ended {window_end(3).isoformat()}, abnormal return (CAR) +5.00%, 3 sessions "
        "before the decision; decay 0.95 (linear over 60 sessions); score +0.95, expected "
        "abnormal drift +5.70% a year, confidence 0.95."
    )
    dwn = qt.alpha_scores(view, inputs, "DWN")[1].text
    assert dwn.endswith(
        "abnormal return (CAR) -3.00%, 30 sessions before the decision; decay 0.50 (linear over "
        "60 sessions); score -0.50, expected abnormal drift -3.00% a year, confidence 0.30."
    )
    old = qt.alpha_scores(view, inputs, "M01")[1].text
    assert old == (
        f"PEAD of M01 at the {DAY} decision (21-session horizon): latest earnings reaction "
        f"window ended {window_end(70).isoformat()}, abnormal return (CAR) +4.00%, 70 sessions "
        "before the decision: older than 60 sessions, so no prediction."
    )
    none = qt.alpha_scores(view, inputs, "M05")[1].text
    assert none == (
        f"PEAD of M05 at the {DAY} decision (21-session horizon): no earnings reaction is "
        "known at the decision, so no prediction."
    )
    spy = qt.alpha_scores(view, inputs, "SPY")[1].text
    assert spy.endswith("SPY is not a member of sp500, so no prediction.")


# --- get_factor_exposures -----------------------------------------------------------------------


def test_factor_exposures_hand_computed(qworld: QuantWorld, inputs: QuantInputs) -> None:
    [item] = qt.factor_exposures(qworld.view(), inputs, "UPP")
    assert item.id == f"qrisk:UPP:{DAY}"
    assert item.text == (
        f"Risk model of UPP (data date {LAST.isoformat()}, 1 session before the decision; 252 "
        "sessions of factor returns): exposures market +1.00, sector Industrials +1.00, momentum "
        "+2.00, value +0.30, quality -0.20, size +0.50, beta +1.10, growth +0.00, leverage +0.00, "
        "liquidity +0.00. Annualised volatility: total 41.4%, factor 26.6%, specific 31.7%; "
        "factor share of variance 41.3%. Largest factor variance contributions: momentum +16.3%, "
        "market +14.7%, Industrials +5.9% of the variance."
    )
    assert item.as_of < qworld.view().as_of.cutoff


def test_factor_exposure_gaps(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    [dropped] = qt.factor_exposures(view, inputs, "M01")
    assert dropped.id == f"gap:M01:{DAY}:get_factor_exposures"
    assert dropped.text == (
        "get_factor_exposures could not be computed for M01: M01 is not in the risk model of "
        f"{LAST.isoformat()} (dropped: exposures)"
    )
    [spy] = qt.factor_exposures(view, inputs, "SPY")
    assert spy.text.endswith(f"SPY is not in the risk model of {LAST.isoformat()}")
    bare = replace(inputs, risk_model=None, missing={"risk_model": "not supplied"})
    [none] = qt.factor_exposures(view, bare, "UPP")
    assert none.id == f"gap:UPP:{DAY}:get_factor_exposures"
    assert (
        none.text
        == "get_factor_exposures could not be computed for UPP: no risk model (not supplied)"
    )


# --- get_crowding -------------------------------------------------------------------------------


def _vols(frame: pd.DataFrame) -> tuple[float, float]:
    mom = frame["momentum"].dropna()
    return (
        float(mom.iloc[-21:].std(ddof=1) * np.sqrt(252)),
        float(mom.iloc[-252:].std(ddof=1) * np.sqrt(252)),
    )


def test_crowding_flag_on_for_the_top_momentum_name(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    [item] = qt.crowding(qworld.view(), inputs, "UPP")
    short, long = _vols(factor_returns())
    ratio = round(short / long, 2)
    assert ratio >= 1.5
    assert item.id == f"qcrowd:UPP:{DAY}"
    assert item.text == (
        f"Momentum crowding of UPP at the {DAY} decision: the momentum factor's return "
        f"volatility is {short * 100:.1f}% a year over the last 21 sessions against "
        f"{long * 100:.1f}% over the last 252 sessions (momentum factor returns through "
        f"{LAST.isoformat()}, 1 session before the decision), ratio {ratio:.2f} (a spike at 1.50 "
        "or more: yes). UPP's momentum exposure +2.00 ranks at percentile 100.0% of the 23 stocks "
        "in the risk model (the top group at 90.0% or more: yes). Crowding flag: ON (spike and "
        "top group)."
    )
    reading = qt.crowding_reading(qworld.view(), inputs, "UPP")
    assert reading.flag is True and reading.percentile == 100.0 and reading.ratio == ratio


def test_crowding_flag_off_outside_the_top_group(qworld: QuantWorld, inputs: QuantInputs) -> None:
    [item] = qt.crowding(qworld.view(), inputs, "DWN")
    pct = round(1 / len(MODEL_NAMES) * 100, 1)
    assert f"momentum exposure -2.00 ranks at percentile {pct:.1f}% of the 23 stocks" in item.text
    assert item.text.endswith(
        "(the top group at 90.0% or more: no). Crowding flag: OFF (spike, but not in the top "
        "group)."
    )


def test_crowding_flag_off_without_a_spike(qworld: QuantWorld, inputs: QuantInputs) -> None:
    calm = factor_returns()
    calm.iloc[-21:, calm.columns.get_loc("momentum")] /= 3.0  # undo the world's spike
    [item] = qt.crowding(qworld.view(), replace(inputs, factor_returns=calm), "UPP")
    assert "(a spike at 1.50 or more: no)" in item.text
    assert item.text.endswith("Crowding flag: OFF (no spike).")


def test_crowding_gaps(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    gap = f"gap:UPP:{DAY}:get_crowding"
    no_returns = replace(inputs, factor_returns=None, missing={"factor_returns": "not supplied"})
    [a] = qt.crowding(view, no_returns, "UPP")
    assert (a.id, a.text) == (
        gap,
        "get_crowding could not be computed for UPP: no factor returns (not supplied)",
    )
    short = replace(inputs, factor_returns=factor_returns().iloc[-100:])
    [b] = qt.crowding(view, short, "UPP")
    assert b.text == (
        "get_crowding could not be computed for UPP: only 100 sessions of momentum factor "
        "returns are known (252 needed)"
    )
    no_model = replace(inputs, risk_model=None, missing={"risk_model": "not supplied"})
    [c] = qt.crowding(view, no_model, "UPP")
    assert c.text == "get_crowding could not be computed for UPP: no risk model (not supplied)"
    [d] = qt.crowding(view, inputs, "M01")
    assert d.text.endswith(
        f"M01 is not in the risk model of {LAST.isoformat()} (dropped: exposures)"
    )
    assert qt.crowding_reading(view, inputs, "M01").flag is None


def test_factor_returns_without_momentum_are_a_crowding_gap(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """The proxy needs the momentum factor's returns (audit coverage)."""
    no_mom = replace(inputs, factor_returns=factor_returns().drop(columns="momentum"))
    [gap] = qt.crowding(qworld.view(), no_mom, "UPP")
    assert (gap.id, gap.text) == (
        f"gap:UPP:{DAY}:get_crowding",
        "get_crowding could not be computed for UPP: the risk model has no momentum factor",
    )


def test_stale_factor_returns_are_a_crowding_gap(qworld: QuantWorld, inputs: QuantInputs) -> None:
    """Audit A3: factor returns that end more than the risk model's `max_stale_sessions` (5)
    sessions before the decision would show an old volatility as today's: a gap that says
    so (the same rule the risk-model build applies to its history)."""
    view = qworld.view()
    full = factor_returns()
    five = replace(inputs, factor_returns=full.iloc[:-4])
    last5 = full.index[-5].date().isoformat()
    [ok] = qt.crowding(view, five, "UPP")
    assert ok.id == f"qcrowd:UPP:{DAY}"
    assert f"(momentum factor returns through {last5}, 5 sessions before the decision)" in ok.text
    six = replace(inputs, factor_returns=full.iloc[:-5])
    last6 = full.index[-6].date().isoformat()
    [gap] = qt.crowding(view, six, "UPP")
    assert (gap.id, gap.text) == (
        f"gap:UPP:{DAY}:get_crowding",
        f"get_crowding could not be computed for UPP: the momentum factor returns end {last6}, "
        "6 sessions before the decision (at most 5 allowed: "
        "quant.risk_model.factor_model.max_stale_sessions)",
    )
    assert qt.crowding_reading(view, six, "UPP").flag is None


@pytest.mark.parametrize("value", [0.0, 0.001, -1 / 3])
def test_constant_momentum_returns_are_a_crowding_gap(
    qworld: QuantWorld, inputs: QuantInputs, value: float
) -> None:
    """Audit A15: momentum returns that are constant over the long window have no volatility,
    so there is no spike to measure. Before the fix 0.0 gave `ratio inf` (a spike) and other
    constants gave a ratio of float noise (pandas' std of a constant is ~1e-19, not 0)."""
    view = qworld.view()
    frame = factor_returns()
    frame.iloc[-FACTOR_SESSIONS:, frame.columns.get_loc("momentum")] = value
    constant = replace(inputs, factor_returns=frame)
    [gap] = qt.crowding(view, constant, "UPP")
    assert (gap.id, gap.text) == (
        f"gap:UPP:{DAY}:get_crowding",
        "get_crowding could not be computed for UPP: the momentum factor's return is the same "
        "in each of the last 252 sessions, so its volatility is zero and there is no spike "
        "to measure",
    )
    assert qt.crowding_reading(view, constant, "UPP").flag is None
    # one different return in the long window is a (small) volatility again: an item
    frame.iloc[-252, frame.columns.get_loc("momentum")] = value + 0.01
    [item] = qt.crowding(view, replace(inputs, factor_returns=frame), "UPP")
    assert item.id == f"qcrowd:UPP:{DAY}"
    assert "ratio 0.00 (a spike at 1.50 or more: no)" in item.text


def test_crowding_of_an_etf_in_the_risk_model_is_a_gap(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """Audit A1: the risk model holds ETFs (time-series betas) beside the stocks; the proxy
    ranks stocks only, so an ETF's crowding is a gap, not a `KeyError` that would fail the
    run when the model asks about an ETF peer."""
    view = qworld.view()
    rm = inputs.risk_model
    assert rm is not None
    as_etf = replace(inputs, risk_model=replace(rm, etfs=(*rm.etfs, "M02")))
    [gap] = qt.crowding(view, as_etf, "M02")
    assert (gap.id, gap.text) == (
        f"gap:M02:{DAY}:get_crowding",
        f"get_crowding could not be computed for M02: M02 is an ETF in the risk model of "
        f"{LAST.isoformat()}, and the crowding proxy ranks the momentum exposure of stocks only",
    )
    [upp] = qt.crowding(view, as_etf, "UPP")
    assert "of the 22 stocks in the risk model" in upp.text
    items = qt.prefetch(view, as_etf, "M02")
    assert f"gap:M02:{DAY}:get_crowding" in [i.id for i in items]


# --- get_pair_relationships ---------------------------------------------------------------------


def test_pair_items(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    [upp] = qt.pair_relationships(view, inputs, "UPP")
    assert upp.id == f"qpair:UPP:{DAY}:M05"
    assert upp.text == (
        f"Pair M05~UPP (Industrials) selected at the {DAY} decision: UPP is the x leg, partner "
        "M05; hedge ratio 0.80 (log prices), half-life 12.5 sessions, Hurst exponent 0.31, "
        "cointegration p-value 0.0120, return correlation 0.82; spread z-score -2.30 over 25 "
        "sessions; state LONG_SPREAD (long M05, short UPP), expected return +12.00% a year of the "
        "pair's gross notional, confidence 0.76."
    )
    [m05] = qt.pair_relationships(view, inputs, "M05")
    assert "M05 is the y leg, partner UPP" in m05.text
    [none] = qt.pair_relationships(view, inputs, "M07")
    assert none.id == f"qpair:M07:{DAY}:none"
    assert none.text == f"M07 is in none of the 1 pairs selected at the {DAY} decision."


def test_flat_and_short_spread_pairs(qworld: QuantWorld, inputs: QuantInputs) -> None:
    table = pairs_table()
    table.loc[0, ["signal", "z", "exp_return"]] = ["FLAT", 0.4, 0.0]
    [flat] = qt.pair_relationships(qworld.view(), replace(inputs, pairs=table), "UPP")
    assert flat.text.endswith(
        "spread z-score +0.40 over 25 sessions; state FLAT (no position), confidence 0.76."
    )
    table.loc[0, ["signal", "z", "exp_return"]] = ["SHORT_SPREAD", 2.6, 0.09]
    [short] = qt.pair_relationships(qworld.view(), replace(inputs, pairs=table), "UPP")
    assert "state SHORT_SPREAD (long UPP, short M05), expected return +9.00% a year" in short.text


def test_pair_gap(qworld: QuantWorld, inputs: QuantInputs) -> None:
    bare = replace(inputs, pairs=None, missing={"pairs": "not computed"})
    [gap] = qt.pair_relationships(qworld.view(), bare, "UPP")
    assert (gap.id, gap.text) == (
        f"gap:UPP:{DAY}:get_pair_relationships",
        "get_pair_relationships could not be computed for UPP: no pairs snapshot (not computed)",
    )


# --- the deterministic summary (D4) -------------------------------------------------------------


def test_quant_summary_hand_computed(qworld: QuantWorld, inputs: QuantInputs) -> None:
    made = handmade(inputs, {"UPP": (1.5, 0.03, 0.5), "DWN": (-1.0, -0.02, 0.4)})
    summary = qt.quant_summary(qworld.view(), made, "UPP")
    # (0.5 x 3% + 0.95 x 5.7%) / 1.45 = 4.769% -> 0.95 of the 5% full score
    assert summary.quant_score == 0.95
    assert summary.factor_share == 0.413
    assert summary.crowding is True
    sigs = {s.name: s for s in summary.signals}
    assert [s.name for s in summary.signals] == [
        "quant_score",
        "factor_risk_notes",
        "crowding_flag",
    ]
    sid = f"qsum:UPP:{DAY}"
    assert (sigs["quant_score"].direction, sigs["quant_score"].strength) == (Direction.LONG, 0.95)
    assert sigs["quant_score"].evidence_ids == (
        sid,
        f"qalpha:UPP:{DAY}:multifactor",
        f"qalpha:UPP:{DAY}:pead",
    )
    assert (sigs["factor_risk_notes"].direction, sigs["factor_risk_notes"].strength) == (
        Direction.FLAT,
        0.41,
    )
    assert sigs["factor_risk_notes"].evidence_ids == (sid, f"qrisk:UPP:{DAY}")
    assert (sigs["crowding_flag"].direction, sigs["crowding_flag"].strength) == (
        Direction.FLAT,
        1.0,
    )
    assert sigs["crowding_flag"].evidence_ids == (sid, f"qcrowd:UPP:{DAY}")
    assert summary.item.id == sid
    assert summary.item.text == (
        f"Deterministic quant summary of UPP at the {DAY} decision (fixed numbers: copy them "
        "exactly, never change them): quant_score +0.95, so the quant_score signal is LONG with "
        "strength 0.95 (the confidence-weighted expected return +4.77% a year of multifactor "
        "+3.00% at confidence 0.50 and PEAD +5.70% at confidence 0.95, divided by the full-score "
        "return 5.00% a year and cut to [-1, 1]; LONG at +0.10 or more, SHORT at -0.10 or less). "
        "The factor_risk_notes signal is FLAT with strength 0.41 (factor share of variance "
        "41.3%). The crowding_flag signal is FLAT with strength 1.00 (crowding flag ON)."
    )


def test_quant_summary_short_flat_and_edges(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    # DWN: multifactor -2% at 0.40 and PEAD -3% at 0.30 -> -2.43% -> -0.49 SHORT
    made = handmade(inputs, {"UPP": (1.5, 0.03, 0.5), "DWN": (-1.0, -0.02, 0.4)})
    dwn = qt.quant_summary(view, made, "DWN")
    assert dwn.quant_score == -0.49
    assert (dwn.signals[0].direction, dwn.signals[0].strength) == (Direction.SHORT, 0.49)
    assert dwn.crowding is False and dwn.signals[2].strength == 0.0
    # exactly +0.10 is LONG; +0.09 is FLAT (M05 has no PEAD)
    edge = handmade(inputs, {"M05": (0.2, 0.005, 0.5), "M06": (0.1, 0.0045, 0.5)})
    assert qt.quant_summary(view, edge, "M05").signals[0].direction is Direction.LONG
    m06 = qt.quant_summary(view, edge, "M06")
    assert (m06.quant_score, m06.signals[0].direction) == (0.09, Direction.FLAT)
    # beyond the full score it is cut to 1
    big = handmade(inputs, {"M05": (3.0, 0.20, 0.9)})
    assert qt.quant_summary(view, big, "M05").quant_score == 1.0


def test_quant_summary_without_models_or_risk(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    bare = replace(
        handmade(inputs, {"UPP": (1.0, 0.01, 0.5)}),
        risk_model=None,
        factor_returns=None,
        missing={"risk_model": "not supplied", "factor_returns": "not supplied"},
    )
    m05 = qt.quant_summary(view, bare, "M05")  # no multifactor row, no PEAD
    assert m05.quant_score is None and m05.no_alpha is True
    assert [(s.direction, s.strength) for s in m05.signals] == [(Direction.FLAT, 0.0)] * 3
    assert m05.signals[1].evidence_ids == (
        f"qsum:M05:{DAY}",
        f"gap:M05:{DAY}:get_factor_exposures",
    )
    assert m05.signals[2].evidence_ids == (f"qsum:M05:{DAY}", f"gap:M05:{DAY}:get_crowding")
    assert m05.item.text == (
        f"Deterministic quant summary of M05 at the {DAY} decision (fixed numbers: copy them "
        "exactly, never change them): no alpha model scores M05 with a confidence above 0.00, so "
        "the quant_score signal is FLAT with strength 0.00. The factor_risk_notes signal is FLAT "
        "with strength 0.00 (no factor risk known). The crowding_flag signal is FLAT with "
        "strength 0.00 (crowding unknown)."
    )
    # a zero-confidence model does not count
    zero = qt.quant_summary(view, handmade(inputs, {"M05": (1.0, 0.03, 0.0)}), "M05")
    assert zero.quant_score is None
    assert "no alpha model scores M05 with a confidence above 0.00, so" in zero.item.text


def test_minus_zero_is_written_as_zero(qworld: QuantWorld, inputs: QuantInputs) -> None:
    tiny = qt.quant_summary(qworld.view(), handmade(inputs, {"M05": (-0.01, -0.0001, 0.5)}), "M05")
    assert tiny.quant_score == 0.0 and "quant_score +0.00" in tiny.item.text


# --- prefetch, the tools, errors ----------------------------------------------------------------


def test_prefetch_order(qworld: QuantWorld, inputs: QuantInputs) -> None:
    items = qt.prefetch(qworld.view(), inputs, "UPP")
    assert [i.id for i in items] == [
        f"qalpha:UPP:{DAY}:multifactor",
        f"qalpha:UPP:{DAY}:pead",
        f"qrisk:UPP:{DAY}",
        f"qcrowd:UPP:{DAY}",
        f"qpair:UPP:{DAY}:M05",
        f"qsum:UPP:{DAY}",
    ]
    cutoff = qworld.view().as_of.cutoff
    assert all(i.as_of < cutoff for i in items)


def test_blocked_or_unknown_symbols_are_data_errors(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    with pytest.raises(DataError, match="ZZZ"):
        qt.prefetch(qworld.view(), inputs, "ZZZ")


def test_a_blocked_peer_is_a_data_error_in_every_tool(
    qworld: QuantWorld, inputs: QuantInputs, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A peer the quality report blocks: each tool raises `DataError` (the registry turns it
    into an error text for the model), so no number of a blocked name is shown (audit
    coverage)."""
    from atlas.data.view import DataView

    monkeypatch.setattr(DataView, "blocked", property(lambda self: frozenset({"DWN"})))
    view = qworld.view()
    for tool in (qt.alpha_scores, qt.factor_exposures, qt.crowding, qt.pair_relationships):
        with pytest.raises(DataError, match="DWN is blocked"):
            tool(view, inputs, "DWN")
    assert qt.crowding(view, inputs, "UPP")[0].id == f"qcrowd:UPP:{DAY}"
    for fn in (qt.alpha_scores, qt.factor_exposures, qt.crowding, qt.pair_relationships):
        with pytest.raises(DataError):
            fn(qworld.view(), inputs, "ZZZ")


def test_the_four_tools(qworld: QuantWorld, inputs: QuantInputs) -> None:
    assert [t.name for t in qt.QUANT_TOOLS] == [
        "get_alpha_scores",
        "get_factor_exposures",
        "get_crowding",
        "get_pair_relationships",
    ]
    assert [t.version for t in qt.QUANT_TOOLS] == [2, 1, 2, 1]  # audit A1-A3
    assert all(t.description.strip() for t in qt.QUANT_TOOLS)
    ctx = AgentContext(qworld.view(), inputs={"symbol": "UPP", "quant": inputs})
    by_name = {t.name: t for t in qt.QUANT_TOOLS}
    args = by_name["get_crowding"].args(symbol="dwn")
    [item] = by_name["get_crowding"].fn(ctx, args)
    assert item.id == f"qcrowd:DWN:{DAY}"
    alpha_ids = [i.id for i in by_name["get_alpha_scores"].fn(ctx, args)]
    assert alpha_ids == [f"qalpha:DWN:{DAY}:multifactor", f"qalpha:DWN:{DAY}:pead"]
    assert by_name["get_factor_exposures"].fn(ctx, args)[0].id == f"qrisk:DWN:{DAY}"
    assert by_name["get_pair_relationships"].fn(ctx, args)[0].id == f"qpair:DWN:{DAY}:none"


def test_tools_need_the_day_s_inputs(qworld: QuantWorld, inputs: QuantInputs) -> None:
    tool = qt.QUANT_TOOLS[0]
    args = tool.args(symbol="UPP")
    with pytest.raises(ConfigError) as error:
        tool.fn(AgentContext(qworld.view(), inputs={"symbol": "UPP"}), args)
    assert str(error.value) == "the quant tools need inputs['quant'] (the day's QuantInputs)"
    with pytest.raises(ConfigError, match="must be a QuantInputs"):
        tool.fn(AgentContext(qworld.view(), inputs={"quant": "x"}), args)
    later = qworld.view(day=pd.Timestamp("2024-03-04").date())
    with pytest.raises(ConfigError, match="not of the decision day 2024-03-04"):
        tool.fn(AgentContext(later, inputs={"quant": inputs}), args)


def test_factor_returns_window_counts_only_known_sessions(inputs: QuantInputs) -> None:
    assert inputs.factor_returns is not None and len(inputs.factor_returns) == FACTOR_SESSIONS
    assert CONFIG.agents.quant.crowding_long_sessions <= FACTOR_SESSIONS


# --- edges found by mutation testing (audit, Task 9) --------------------------------------------


def with_settings(
    *, quant: dict[str, object] | None = None, pead: dict[str, object] | None = None
) -> AtlasConfig:
    """`CONFIG` with some `agents.quant` or `quant.alpha.pead` settings changed."""
    agents = CONFIG.agents.model_copy(
        update={"quant": CONFIG.agents.quant.model_copy(update=quant or {})}
    )
    alpha = CONFIG.quant.alpha.model_copy(
        update={"pead": CONFIG.quant.alpha.pead.model_copy(update=pead or {})}
    )
    return CONFIG.model_copy(
        update={"agents": agents, "quant": CONFIG.quant.model_copy(update={"alpha": alpha})}
    )


def test_items_are_atlas_evidence(qworld: QuantWorld, inputs: QuantInputs) -> None:
    items = qt.prefetch(qworld.view(), inputs, "M01")  # holds gap items too
    assert {i.source for i in items} == {"atlas"}
    assert any(i.id.startswith("gap:") for i in items)


def test_a_component_that_rounds_to_zero_is_written_plus_zero(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    comps = inputs.components.copy()
    comps.loc["UPP", "reversal"] = -0.001
    text = qt.alpha_scores(qworld.view(), replace(inputs, components=comps), "UPP")[0].text
    assert "reversal +0.00" in text and "-0.00" not in text


def test_the_multifactor_view_is_rounded_as_shown(inputs: QuantInputs) -> None:
    made = handmade(inputs, {"UPP": (1.0, 0.012345, 0.456)})
    assert qt.multifactor_view(made, "UPP") == qt.ModelView("multifactor", 0.0123, 0.46)


def test_the_pead_view_is_rounded_as_shown(qworld: QuantWorld) -> None:
    """UPP's reaction: score +0.95; a drift of 6.1234% a year gives 5.81723%, kept as 0.0582."""
    view = qworld.view(config=with_settings(pead={"drift_ann": 0.061234}))
    model = qt.pead_reading(view, "UPP").view
    assert model is not None
    assert (model.exp_return, model.confidence) == (0.0582, 0.95)


def test_coverage_exactly_at_the_minimum_is_enough(qworld: QuantWorld, inputs: QuantInputs) -> None:
    """A name whose components cover exactly `min_coverage` (60%) of the weight but is not
    scored lacks a residual volatility, not coverage."""
    at_min = replace(
        inputs,
        coverage=inputs.coverage.copy().where(inputs.coverage.index != "UPP", 0.6),
        multifactor=inputs.multifactor.drop(index="UPP"),
    )
    text = qt.alpha_scores(qworld.view(), at_min, "UPP")[0].text
    assert "not scored: no residual volatility is known to turn its score into a return." in text


def test_a_missing_piece_without_a_reason_is_not_supplied(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    view = qworld.view()
    bare = replace(inputs, risk_model=None, factor_returns=None, pairs=None, missing={})
    [risk] = qt.factor_exposures(view, bare, "UPP")
    assert risk.text.endswith("UPP: no risk model (not supplied)")
    no_returns = replace(inputs, factor_returns=None, missing={})
    [crowd] = qt.crowding(view, no_returns, "UPP")
    assert crowd.text.endswith("UPP: no factor returns (not supplied)")
    told = replace(inputs, factor_returns=None, missing={"factor_returns": "store empty"})
    assert qt.crowding(view, told, "UPP")[0].text.endswith("UPP: no factor returns (store empty)")
    [pair] = qt.pair_relationships(view, bare, "UPP")
    assert pair.text.endswith("no pairs snapshot (not supplied)")


def test_momentum_returns_that_are_all_missing_are_too_few(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    frame = factor_returns()
    frame["momentum"] = np.nan
    [gap] = qt.crowding(qworld.view(), replace(inputs, factor_returns=frame), "UPP")
    assert gap.text == (
        "get_crowding could not be computed for UPP: only 0 sessions of momentum factor returns "
        "are known (252 needed)"
    )


def test_exactly_the_long_window_of_returns_is_enough(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    [item] = qt.crowding(
        qworld.view(), replace(inputs, factor_returns=factor_returns().iloc[-252:]), "UPP"
    )
    assert item.id == f"qcrowd:UPP:{DAY}"


def test_a_ratio_of_exactly_the_threshold_is_a_spike(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """The last 21 momentum returns scaled (bisection) until the rounded ratio is 1.50."""
    base = factor_returns()
    col = base.columns.get_loc("momentum")

    def ratio(mult: float) -> tuple[float, pd.DataFrame]:
        frame = base.copy()
        frame.iloc[-21:, col] = base.iloc[-21:, col] / 3.0 * mult  # undo the world's spike
        short, long = _vols(frame)
        return short / long, frame

    lo, hi = 0.5, 3.0
    for _ in range(60):
        mid = (lo + hi) / 2
        value, frame = ratio(mid)
        if round(value, 2) == 1.5:
            break
        lo, hi = (mid, hi) if value < 1.5 else (lo, mid)
    assert round(value, 2) == 1.5
    reading = qt.crowding_reading(qworld.view(), replace(inputs, factor_returns=frame), "UPP")
    assert reading.ratio == 1.5 and reading.flag is True
    assert "ratio 1.50 (a spike at 1.50 or more: yes)" in str(reading.text)


def test_the_percentile_is_rounded_to_one_decimal(qworld: QuantWorld, inputs: QuantInputs) -> None:
    reading = qt.crowding_reading(qworld.view(), inputs, "DWN")
    assert reading.percentile == 4.3  # 1 of 23 stocks: 4.3478...%


def test_the_top_group_starts_at_the_quantile(qworld: QuantWorld, inputs: QuantInputs) -> None:
    """The second-highest momentum exposure of 23 stocks ranks at 95.7% (22/23): in the top
    group at a quantile of 0.957, not at 0.958."""
    rm = inputs.risk_model
    assert rm is not None
    stocks = [s for s in rm.symbols if s not in rm.etfs]
    second = rm.exposures.loc[stocks, "momentum"].astype("float64").sort_values().index[-2]
    for quantile, top in ((0.957, True), (0.958, False)):
        view = qworld.view(config=with_settings(quant={"crowding_top_quantile": quantile}))
        reading = qt.crowding_reading(view, inputs, str(second))
        assert reading.percentile == 95.7
        assert f"(the top group at {quantile * 100:.1f}% or more: {'yes' if top else 'no'})" in str(
            reading.text
        )


def test_a_score_of_exactly_minus_the_threshold_is_short(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """-0.5% a year at confidence 0.5 (M05 has no PEAD) is -0.10 of the 5% full score."""
    made = handmade(inputs, {"M05": (-0.2, -0.005, 0.5)})
    summary = qt.quant_summary(qworld.view(), made, "M05")
    assert summary.quant_score == -0.1
    assert summary.signals[0].direction is Direction.SHORT


def test_the_combined_return_behind_the_score(qworld: QuantWorld, inputs: QuantInputs) -> None:
    view = qworld.view()
    made = handmade(inputs, {"UPP": (1.5, 0.03, 0.5), "DWN": (-1.0, -0.02, 0.4)})
    # (0.5 x 3% + 0.95 x 5.7%) / 1.45 = 4.76897% -> 0.0477
    assert qt.quant_summary(view, made, "UPP").combined == 0.0477
    assert qt.quant_summary(view, made, "M05").combined is None  # no model scores M05
    crash = handmade(inputs, {"M05": (-3.0, -0.20, 0.9)})
    assert qt.quant_summary(view, crash, "M05").quant_score == -1.0


def test_the_volatilities_are_sample_standard_deviations(
    qworld: QuantWorld, inputs: QuantInputs
) -> None:
    """ddof 1, as everywhere in the risk stack: a scale of the last 21 returns where the ratio
    of sample deviations and the ratio with ddof 2 round differently pins the convention."""
    base = factor_returns()
    col = base.columns.get_loc("momentum")
    for step in range(200):
        frame = base.copy()
        frame.iloc[-21:, col] = base.iloc[-21:, col] * (0.5 + step * 0.01)
        mom = frame["momentum"]
        short = mom.iloc[-21:].std(ddof=1)
        sample, ddof2 = short / mom.iloc[-252:].std(ddof=1), short / mom.iloc[-252:].std(ddof=2)
        if round(sample, 2) != round(ddof2, 2):
            break
    assert round(sample, 2) != round(ddof2, 2)
    reading = qt.crowding_reading(qworld.view(), replace(inputs, factor_returns=frame), "UPP")
    assert reading.ratio == round(sample, 2)
