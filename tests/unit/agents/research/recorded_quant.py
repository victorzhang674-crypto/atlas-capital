"""The recorded live run of the quant analyst (Stage 34): AAPL as of 2024-05-01.

The fixture folder holds `quant/` (the day's `QuantInputs` built by `load_quant_inputs` on the
main lake: the Stage 22 multi-factor alpha, the stored Stage 19 risk model and factor returns,
the Stage 23 pairs snapshot; passed as `inputs["quant"]`, as the fund graph will), `lake/` (the
slice the run read, `atlas data slice`), `llm_cache.jsonl` (`atlas llm cache export`),
`expected_report.json` and `run.json`. `replay_lake` (shared with Stage 29's helper) copies the
slice and loads the cache, so a test needs no lake, no key and no provider.
"""

from datetime import date

from recorded import REPO_ROOT

from atlas.quant.agent_inputs import QuantInputs

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "recorded" / "stage-34-quant-aapl-2024-05-01"
SYMBOL = "AAPL"
AS_OF = date(2024, 5, 1)


def recorded_inputs() -> QuantInputs:
    """`quant/`: the quant inputs the run was given."""
    return QuantInputs.read(FIXTURE / "quant")
