"""The Director's draft contract and its checks (Stage 36, plan D5). Each rule is exercised
at, just inside and just outside its boundary."""

from dataclasses import dataclass
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.agents.thesis.checks import director_problems
from atlas.agents.thesis.draft import DirectorDraft
from atlas.core.config import DirectorConfig
from atlas.core.types import Catalyst, Direction, ReturnDistribution

CFG = DirectorConfig()
AS_OF = date(2024, 5, 1)
CLOSE = 170.0
CATALOG = ("pe_ratio", "sentiment_score")
RATIONALE = "Margins and the pullback support a rise [E:rpt:fundamental:summary]."


def draft(**over: Any) -> DirectorDraft:
    fields: dict[str, Any] = {
        "direction": Direction.LONG,
        "exp_return": ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        "horizon_days": 40,
        "conviction": 0.6,
        "catalysts": (Catalyst(description="Q3 results", expected_date=date(2024, 8, 1)),),
        "kill_criteria": ("price_below(150)", "drawdown_from_entry(0.12)"),
        "evidence": ("rpt:fundamental:summary", "rpt:technical:summary", "rpt:news:summary"),
        "rationale": RATIONALE,
    }
    fields.update(over)
    return DirectorDraft(**fields)


@dataclass
class Ctx:
    balance: float = 0.5
    close: float = CLOSE
    prior: bool = False


def problems(d: DirectorDraft, ctx: Ctx | None = None, *, cfg: DirectorConfig = CFG) -> list[str]:
    ctx = ctx or Ctx()
    return list(
        director_problems(
            d,
            config=cfg,
            balance=ctx.balance,
            last_close=ctx.close,
            as_of=AS_OF,
            metrics=CATALOG,
            has_prior=ctx.prior,
        )
    )


def has(found: list[str], text: str) -> bool:
    return any(text in p for p in found)


def test_a_good_draft_has_no_problems() -> None:
    assert problems(draft()) == []


# --- the contract of the draft itself ---------------------------------------------------


def test_draft_has_no_identity_fields() -> None:
    for name in ("id", "ticker", "as_of", "status"):
        assert name not in DirectorDraft.model_fields


def test_draft_refuses_unknown_fields_and_unordered_quantiles() -> None:
    with pytest.raises(ValidationError):
        draft(ticker="AAPL")
    with pytest.raises(ValidationError):
        draft(exp_return={"p10": 0.1, "p50": 0.0, "p90": 0.2})


def test_draft_needs_an_nonempty_rationale_and_a_kill_criterion_list() -> None:
    with pytest.raises(ValidationError):
        draft(rationale="  ")
    assert draft(kill_criteria=()).kill_criteria == ()  # the check, not the type, refuses it


# --- rule 1: the return band ------------------------------------------------------------


def test_band_must_not_claim_certainty_or_be_absurd() -> None:
    narrow = ReturnDistribution(p10=0.039, p50=0.04, p90=0.0489)  # width 0.0099 < 0.01
    assert has(problems(draft(exp_return=narrow)), "band")
    edge = ReturnDistribution(p10=0.03, p50=0.04, p90=0.04)  # width exactly 0.01
    assert not has(problems(draft(exp_return=edge)), "band")
    wide_ok = ReturnDistribution(p10=-0.7, p50=0.04, p90=0.8)  # width 1.5
    assert not has(problems(draft(exp_return=wide_ok)), "band")
    wide = ReturnDistribution(p10=-0.7, p50=0.04, p90=0.81)  # width 1.51
    assert has(problems(draft(exp_return=wide)), "band")


# --- rule 2: direction vs p50 -----------------------------------------------------------


@pytest.mark.parametrize(
    ("direction", "p50", "ok"),
    [
        (Direction.LONG, 0.005, True),
        (Direction.LONG, 0.0049, False),
        (Direction.LONG, -0.04, False),
        (Direction.SHORT, -0.005, True),
        (Direction.SHORT, -0.0049, False),
        (Direction.SHORT, 0.04, False),
        (Direction.FLAT, 0.005, True),
        (Direction.FLAT, -0.005, True),
        (Direction.FLAT, 0.0051, False),
        (Direction.FLAT, -0.0051, False),
    ],
)
def test_direction_agrees_with_the_median(direction: Direction, p50: float, ok: bool) -> None:
    dist = ReturnDistribution(p10=p50 - 0.08, p50=p50, p90=p50 + 0.08)
    kill = (
        ("price_above(190)", "drawdown_from_entry(0.1)")
        if direction is Direction.SHORT
        else ("price_below(150)", "price_above(190)")
        if direction is Direction.FLAT
        else ("price_below(150)",)
    )
    found = problems(draft(direction=direction, exp_return=dist, kill_criteria=kill))
    assert has(found, "median") is not ok


# --- rule 3: conviction against the debate ----------------------------------------------


def test_conviction_cap_follows_the_debate_balance() -> None:
    # cap = 0.35 + 0.60 * |balance|
    assert not has(problems(draft(conviction=0.35), Ctx(balance=0.0)), "conviction")
    assert has(problems(draft(conviction=0.36), Ctx(balance=0.0)), "conviction")
    assert not has(problems(draft(conviction=0.65), Ctx(balance=0.5)), "conviction")
    assert has(problems(draft(conviction=0.66), Ctx(balance=0.5)), "conviction")
    assert not has(problems(draft(conviction=0.95), Ctx(balance=-1.0)), "conviction")


def test_a_divergence_note_lifts_the_cap() -> None:
    note = "The debate underrates the buyback [E:rpt:fundamental:summary]."
    assert not has(
        problems(draft(conviction=0.9, divergence_note=note), Ctx(balance=0.0)), "conviction"
    )


def test_a_note_that_does_not_cite_does_not_count() -> None:
    found = problems(draft(conviction=0.9, divergence_note="I just feel so."), Ctx(balance=0.0))
    assert has(found, "divergence_note")


def test_direction_against_the_debate_needs_a_note() -> None:
    long_vs_bear = problems(draft(conviction=0.3), Ctx(balance=-0.3))
    assert has(long_vs_bear, "against the debate")
    assert not has(problems(draft(conviction=0.3), Ctx(balance=-0.29)), "against the debate")
    short = draft(
        direction=Direction.SHORT,
        exp_return=ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
        kill_criteria=("price_above(190)",),
        conviction=0.3,
    )
    assert has(problems(short, Ctx(balance=0.3)), "against the debate")
    assert not has(problems(short, Ctx(balance=0.29)), "against the debate")
    assert not has(problems(short, Ctx(balance=-0.6)), "against the debate")


def test_against_the_debate_is_lifted_by_a_citing_note() -> None:
    note = "Bear case relies on a stale margin [E:rpt:fundamental:summary]."
    found = problems(draft(conviction=0.3, divergence_note=note), Ctx(balance=-0.8))
    assert not has(found, "against the debate")


def test_a_flat_thesis_is_never_against_the_debate() -> None:
    flat = draft(
        direction=Direction.FLAT,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.0, p90=0.05),
        kill_criteria=("price_below(150)", "price_above(190)"),
        conviction=0.3,
    )
    assert not has(problems(flat, Ctx(balance=-0.9)), "against the debate")


# --- rule 4: kill criteria --------------------------------------------------------------


def test_kill_criteria_count_is_one_to_the_maximum() -> None:
    assert has(problems(draft(kill_criteria=())), "kill criteria")
    six = (
        "price_below(150)",
        "price_below(140)",
        "price_below(130)",
        "price_below(120)",
        "price_below(110)",
        "price_below(100)",
    )
    assert not has(problems(draft(kill_criteria=six)), "at most")
    assert has(problems(draft(kill_criteria=(*six, "price_below(90)"))), "at most")


def test_unparseable_criteria_are_named() -> None:
    found = problems(draft(kill_criteria=("price_below(150)", "the story breaks")))
    assert has(found, "the story breaks")
    assert has(problems(draft(kill_criteria=("price_below(-1)",))), "price_below(-1)")


def test_a_hard_stop_is_required() -> None:
    soft = ("metric_below(pe_ratio, 5)", "date_passed(2024-07-01)")
    assert has(problems(draft(kill_criteria=soft)), "hard stop")
    assert not has(problems(draft(kill_criteria=("drawdown_from_entry(0.1)", *soft))), "hard stop")
    assert not has(problems(draft(kill_criteria=("price_below(150)", *soft))), "hard stop")


def test_the_hard_stop_must_be_on_the_adverse_side() -> None:
    # a LONG thesis whose only price criterion is a ceiling has no stop
    assert has(problems(draft(kill_criteria=("price_above(190)",))), "hard stop")
    short = draft(
        direction=Direction.SHORT,
        exp_return=ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
        conviction=0.3,
    )
    assert has(problems(short.model_copy(update={"kill_criteria": ("price_below(150)",)})), "hard")
    ok = short.model_copy(update={"kill_criteria": ("price_above(190)",)})
    assert not has(problems(ok, Ctx(balance=0.0)), "hard stop")


def test_a_price_criterion_already_hit_is_vacuous() -> None:
    assert has(problems(draft(kill_criteria=("price_below(170)",))), "already")  # == close
    assert has(problems(draft(kill_criteria=("price_below(171)", "price_below(150)"))), "already")
    assert not has(problems(draft(kill_criteria=("price_below(169.99)",))), "already")
    short = draft(
        direction=Direction.SHORT,
        exp_return=ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
        conviction=0.3,
        kill_criteria=("price_above(170)",),
    )
    assert has(problems(short, Ctx(balance=0.0)), "already")
    short2 = short.model_copy(update={"kill_criteria": ("price_above(170.01)",)})
    assert not has(problems(short2, Ctx(balance=0.0)), "already")


def test_a_date_must_lie_after_the_as_of() -> None:
    assert has(
        problems(draft(kill_criteria=("price_below(150)", "date_passed(2024-05-01)"))), "already"
    )
    assert not has(
        problems(draft(kill_criteria=("price_below(150)", "date_passed(2024-05-02)"))), "already"
    )


def test_a_metric_must_be_in_the_catalog() -> None:
    bad = problems(draft(kill_criteria=("price_below(150)", "metric_below(roe, 0.1)")))
    assert has(bad, "roe")
    good = problems(draft(kill_criteria=("price_below(150)", "metric_below(pe_ratio, 5)")))
    assert not has(good, "roe")
    assert not has(
        problems(draft(kill_criteria=("price_below(150)", "metric_above(sentiment_score, 0.9)"))),
        "metric",
    )


def test_duplicates_after_normalisation_are_refused() -> None:
    dup = problems(draft(kill_criteria=("price_below(150)", "price_below( 150.0 )")))
    assert has(dup, "duplicate")


def test_flat_refuses_a_drawdown() -> None:
    flat = draft(
        direction=Direction.FLAT,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.0, p90=0.05),
        kill_criteria=("drawdown_from_entry(0.1)", "price_below(150)", "price_above(190)"),
        conviction=0.3,
    )
    assert has(problems(flat, Ctx(balance=0.0)), "FLAT")


# --- rule 5: horizon and catalysts ------------------------------------------------------


def test_horizon_bounds() -> None:
    assert has(problems(draft(horizon_days=4)), "horizon")
    assert not has(problems(draft(horizon_days=5)), "horizon")
    assert not has(problems(draft(horizon_days=126)), "horizon")
    assert has(problems(draft(horizon_days=127)), "horizon")


def test_catalysts_are_dated_after_the_as_of() -> None:
    today = Catalyst(description="old news", expected_date=AS_OF)
    assert has(problems(draft(catalysts=(today,))), "catalyst")
    undated = Catalyst(description="the next product cycle")
    assert not has(problems(draft(catalysts=(undated,))), "catalyst")
    tomorrow = Catalyst(description="x", expected_date=date(2024, 5, 2))
    assert not has(problems(draft(catalysts=(tomorrow,))), "catalyst")


# --- rule 6: evidence and rationale -----------------------------------------------------


def test_evidence_needs_enough_distinct_items() -> None:
    two = ("rpt:fundamental:summary", "rpt:technical:summary")
    assert has(problems(draft(evidence=two)), "distinct")
    assert has(problems(draft(evidence=(*two, "rpt:technical:summary"))), "distinct")
    assert not has(problems(draft(evidence=(*two, "rpt:news:summary"))), "distinct")


def test_the_rationale_must_cite_and_be_short() -> None:
    assert has(problems(draft(rationale="Looks good.")), "cite")
    long = "[E:rpt:fundamental:summary] " + "y" * 1200  # 1,228 characters
    assert has(problems(draft(rationale=long)), "1200")


def test_exactly_the_limit_is_allowed() -> None:
    body = "[E:rpt:fundamental:summary] " + "y" * (1200 - len("[E:rpt:fundamental:summary] "))
    assert len(body) == 1200
    assert not has(problems(draft(rationale=body)), "1200")


# --- changes from the prior thesis ------------------------------------------------------


def test_a_revision_says_what_changed_and_a_first_thesis_does_not() -> None:
    assert has(problems(draft(), Ctx(prior=True)), "changes_from_prior")
    assert not has(
        problems(draft(changes_from_prior="Moved the stop up."), Ctx(prior=True)),
        "changes_from_prior",
    )
    assert has(problems(draft(changes_from_prior="Moved the stop up.")), "changes_from_prior")


def test_config_numbers_drive_the_limits() -> None:
    tight = DirectorConfig(max_kill_criteria=1, min_evidence=4, edge_band=0.05)
    found = problems(draft(), cfg=tight)
    assert has(found, "median")  # p50 0.04 < 0.05
    assert has(found, "distinct")
    assert has(found, "at most 1")  # two criteria against a maximum of one


# --- Stage 36 Task 14: mutation survivors (whole messages, tolerance edges, flags) --------

_SHORT = {
    "direction": Direction.SHORT,
    "exp_return": ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
    "conviction": 0.3,
}
_FLAT = {
    "direction": Direction.FLAT,
    "exp_return": ReturnDistribution(p10=-0.05, p50=0.0, p90=0.05),
    "conviction": 0.3,
}
_NOT_A_CALL = "is not one call of the form name(argument, ...)"
_STOP = "Add a hard stop: drawdown_from_entry or {} on the adverse side of a {} thesis."
_VACUOUS = "Kill criterion price_{}(500) is already hit by the last close 170: put the level {} it."


@pytest.mark.parametrize(
    ("d", "ctx", "expected"),
    [
        (
            draft(conviction=0.9, divergence_note="I just feel so."),
            Ctx(balance=0.0),
            [
                "divergence_note must cite the evidence behind it with [E:<id>] tags.",
                "conviction 0.90 is above 0.35, the most a debate balance of +0.00 supports: "
                "lower it, or explain in divergence_note.",
            ],
        ),
        (
            draft(conviction=0.9, divergence_note="Buyback [E:rpt:fundamental:summary]."),
            Ctx(balance=0.0),
            [],
        ),
        (
            draft(kill_criteria=("the story breaks",)),
            Ctx(),
            [f"kill criterion 'the story breaks': {_NOT_A_CALL}"],  # no hard-stop demand
        ),
        (
            draft(kill_criteria=("the story breaks", "price_below(500)")),
            Ctx(),
            [
                f"kill criterion 'the story breaks': {_NOT_A_CALL}",
                _VACUOUS.format("below", "below"),
            ],
        ),
        (
            draft(kill_criteria=("price_below(150)", "price_below(150.0)", "price_below(500)")),
            Ctx(),
            [
                "duplicate kill criterion price_below(150): list each once.",
                _VACUOUS.format("below", "below"),
            ],
        ),
        (
            draft(kill_criteria=("drawdown_from_entry(0.1)", "price_above(100)")),
            Ctx(),
            [
                "Kill criterion price_above(100) is already hit by the last close 170: "
                "put the level above it."
            ],
        ),
        (
            draft(kill_criteria=("price_below(150)", "metric_below(roe, 0.1)")),
            Ctx(),
            [
                "Kill criterion metric_below(roe, 0.1): metric 'roe' is not in the catalog "
                "(pe_ratio, sentiment_score)."
            ],
        ),
        (draft(kill_criteria=("price_above(190)",)), Ctx(), [_STOP.format("price_below", "LONG")]),
        (
            draft(kill_criteria=("price_below(150)",), **_SHORT),
            Ctx(balance=0.0),
            [_STOP.format("price_above", "SHORT")],
        ),
        (
            draft(kill_criteria=("metric_below(pe_ratio, 5)",), **_FLAT),
            Ctx(balance=0.0),
            # Stage 36 Task 14 (finding A7): a FLAT thesis is refused a drawdown, so its
            # repair message must not offer one.
            ["Add a hard stop: price_below or price_above (a FLAT thesis has no drawdown)."],
        ),
        (
            draft(conviction=0.3),
            Ctx(balance=-0.5),
            [
                "The LONG thesis goes against the debate (balance -0.50, the bear side won): "
                "justify it in divergence_note with citations."
            ],
        ),
        (
            draft(kill_criteria=("price_above(190)",), **_SHORT),
            Ctx(balance=0.5),
            [
                "The SHORT thesis goes against the debate (balance +0.50, the bull side won): "
                "justify it in divergence_note with citations."
            ],
        ),
        (
            draft(
                kill_criteria=("price_above(190)",),
                **{**_SHORT, "exp_return": ReturnDistribution(p10=-0.1, p50=0.0, p90=0.1)},
            ),
            Ctx(balance=0.0),
            ["A SHORT thesis needs a median (p50) of at most -0.005, not +0.000."],
        ),
        (
            draft(rationale="No tags here."),
            Ctx(),
            ["The rationale must cite its evidence with [E:<id>] tags."],
        ),
        (
            draft(),
            Ctx(prior=True),
            ["changes_from_prior must say what changed from the prior thesis."],
        ),
        (
            draft(changes_from_prior="x"),
            Ctx(),
            ["changes_from_prior must be empty: there is no prior thesis."],
        ),
    ],
)
def test_each_problem_is_one_whole_sentence(
    d: DirectorDraft, ctx: Ctx, expected: list[str]
) -> None:
    assert problems(d, ctx) == expected


def test_an_empty_catalog_is_named_empty() -> None:
    found = director_problems(
        draft(kill_criteria=("price_below(150)", "metric_below(roe, 0.1)")),
        config=CFG,
        balance=0.5,
        last_close=CLOSE,
        as_of=AS_OF,
        metrics=(),
        has_prior=False,
    )
    assert found == (
        "Kill criterion metric_below(roe, 0.1): metric 'roe' is not in the catalog (empty).",
    )


_TOL = 1e-12


@pytest.mark.parametrize(
    ("d", "ctx"),
    [
        # each limit holds within its 1e-12 tolerance: a value exactly at the tolerance edge passes
        (draft(exp_return=ReturnDistribution(p10=0.0, p50=0.005, p90=0.01 - _TOL)), Ctx()),
        (draft(exp_return=ReturnDistribution(p10=0.0, p50=0.04, p90=1.5 + _TOL)), Ctx()),
        (draft(exp_return=ReturnDistribution(p10=-0.05, p50=0.005 - _TOL, p90=0.12)), Ctx()),
        (
            draft(
                kill_criteria=("price_above(190)",),
                **{
                    **_SHORT,
                    "exp_return": ReturnDistribution(p10=-0.1, p50=-0.005 + _TOL, p90=0.1),
                },
            ),
            Ctx(balance=0.0),
        ),
        (
            draft(
                kill_criteria=("price_below(150)", "price_above(190)"),
                **{
                    **_FLAT,
                    "exp_return": ReturnDistribution(p10=-0.05, p50=0.005 + _TOL, p90=0.05),
                },
            ),
            Ctx(balance=0.0),
        ),
        (draft(conviction=0.35 + _TOL), Ctx(balance=0.0)),
    ],
)
def test_limits_hold_within_their_tolerance(d: DirectorDraft, ctx: Ctx) -> None:
    assert problems(d, ctx) == []


def test_a_balance_at_the_against_limit_within_tolerance_counts_as_against() -> None:
    long_case = problems(draft(conviction=0.3), Ctx(balance=-CFG.against_balance + _TOL))
    assert has(long_case, "goes against the debate")
    short = draft(kill_criteria=("price_above(190)",), **_SHORT)
    assert has(problems(short, Ctx(balance=CFG.against_balance - _TOL)), "goes against the debate")
