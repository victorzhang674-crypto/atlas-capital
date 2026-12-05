"""Investment theses (Stage 36): the kill-criteria DSL, the thesis registry with its lifecycle
and review triggers, the Director's draft and checks, and the rendering of a thesis.

`kill_criteria` parses and evaluates the DSL against a point-in-time `KillContext` (`context`);
`draft` is the model's `DirectorDraft` and `checks.director_problems` its checks; `registry` keeps
the append-only versions and statuses; `review` applies the daily kill / expiry / review rules;
`prediction` turns a thesis into the `Prediction` Stage 53 scores; `render` prints and pages it.
"""

from atlas.agents.thesis.checks import director_problems
from atlas.agents.thesis.context import (
    SENTIMENT_METRIC,
    event_types,
    kill_context,
    latest_close,
    metric_catalog,
    metric_value,
    next_earnings,
)
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.kill_criteria import (
    MAX_LENGTH,
    PREDICATES,
    Criterion,
    CriterionResult,
    DateIsPast,
    DrawdownFromEntry,
    EventOccurred,
    KillContext,
    MetricAbove,
    MetricBelow,
    PriceAbove,
    PriceBelow,
    Status,
    check_for_direction,
    evaluate,
    evaluate_all,
    parse_criterion,
)
from atlas.agents.thesis.prediction import (
    implied_cdf,
    implied_confidence,
    prediction_id_for,
    thesis_prediction,
)
from atlas.agents.thesis.registry import (
    FINISHED,
    ThesisRecord,
    ThesisRegistry,
    thesis_from_row,
    thesis_row,
)
from atlas.agents.thesis.render import render_html, render_text
from atlas.agents.thesis.review import (
    ReviewAction,
    ReviewReport,
    evaluate_daily,
    initial_review_due,
    review,
    thesis_sigma,
)

__all__ = [
    "FINISHED",
    "MAX_LENGTH",
    "PREDICATES",
    "SENTIMENT_METRIC",
    "Criterion",
    "CriterionResult",
    "DateIsPast",
    "DirectorDraft",
    "DrawdownFromEntry",
    "EventOccurred",
    "KillContext",
    "MetricAbove",
    "MetricBelow",
    "PriceAbove",
    "PriceBelow",
    "ReviewAction",
    "ReviewReport",
    "Status",
    "ThesisRecord",
    "ThesisRegistry",
    "check_for_direction",
    "director_problems",
    "evaluate",
    "evaluate_all",
    "evaluate_daily",
    "event_types",
    "implied_cdf",
    "implied_confidence",
    "initial_review_due",
    "kill_context",
    "latest_close",
    "metric_catalog",
    "metric_value",
    "next_earnings",
    "parse_criterion",
    "prediction_id_for",
    "render_html",
    "render_text",
    "review",
    "thesis_from_row",
    "thesis_prediction",
    "thesis_row",
    "thesis_sigma",
]
