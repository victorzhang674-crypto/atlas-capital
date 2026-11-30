"""The recorded live run of the macro economist (Stage 33): as of 2020-03-16, the Monday after
the Fed's Sunday cut to zero in the COVID crash.

The fixture folder holds `lake/` (the rows the run read, built by the stage's
`artifacts/record_fixture.py`: the dashboard series since 2008, the macro calendar, the macro
ETFs' prices since 2019-06, market-wide news since 2020-02-29, instruments and membership),
`regime.json` (`regime_at` on the main lake that day: its inputs are far too large for a
fixture, so the replay passes it as `inputs["regime"]`, as the fund graph does),
`llm_cache.jsonl` (`atlas llm cache export`), `expected_report.json` and `run.json`.
`replay_lake` (Stage 29's helper) copies the slice and loads the cache.

Pre-registered before the recording (plan.md D15): "low risk appetite" means
`risk_appetite <= LOW_RISK_APPETITE`.
"""

from datetime import date

from recorded import REPO_ROOT

from atlas.quant.regime import RegimeState

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "recorded" / "stage-33-macro-2020-03-16"
AS_OF = date(2020, 3, 16)
LOW_RISK_APPETITE = 0.3


def recorded_regime() -> RegimeState:
    """The day's regime as computed on the main lake (`regime.json`)."""
    return RegimeState.model_validate_json((FIXTURE / "regime.json").read_text(encoding="utf-8"))
