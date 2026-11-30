"""Stage 33 Task 10: the macro economist's prefetch on the main lake (read only).

For each day: the regime (`regime_at`, timed), the five tools' prefetch (timed), the item count
per kind, every `gap:` item and the items that say a value is missing, and the prompt's ETF and
sector lists. Run from the worktree root:

    uv run python -u Planning/stages/stage-33-macro-economist/artifacts/real_lake_check.py
"""

import time
from collections import Counter
from datetime import date
from pathlib import Path

from atlas.agents.context import AgentContext
from atlas.agents.research import MacroEconomist
from atlas.agents.tools.macro_tools import justifiers, prefetch
from atlas.core.config import load_config
from atlas.core.errors import DataError
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.quant.regime import regime_at

ROOT = Path(__file__).resolve().parents[4]
MAIN_LAKE = Path.home() / "Projects" / "atlas-capital" / "data"
DAYS = (date(2016, 1, 4), date(2020, 3, 16), date(2022, 6, 15), date(2024, 5, 1))


def main() -> None:
    config = load_config(
        "dev", overrides={"data": {"lake_path": str(MAIN_LAKE)}}, config_dir=ROOT / "config"
    )
    lake = Lake(MAIN_LAKE)
    agent = MacroEconomist(LLMGateway(FakeLLM({}), config), config=config)
    for day in DAYS:
        print(f"\n===== {day} =====")
        started = time.monotonic()
        view = DataView(lake, day, config)
        try:
            state = regime_at(view)
            error = None
            print(
                f"regime_at {time.monotonic() - started:.1f} s (incl. the view's first reads): "
                f"{state.vol_regime} / {state.trend_regime}, stress {state.stress_flag}, "
                f"risk scalar {state.risk_scalar}"
            )
        except DataError as exc:
            state, error = None, str(exc)
            print(f"regime_at failed after {time.monotonic() - started:.1f} s: {exc}")
        started = time.monotonic()
        items = prefetch(view, state, error)
        took = time.monotonic() - started
        kinds = Counter(item.id.split(":")[0] for item in items)
        print(f"prefetch {took:.1f} s: {len(items)} items {dict(kinds)}")
        started = time.monotonic()
        again = prefetch(view, state, error)
        print(
            f"prefetch again on the same view {time.monotonic() - started:.2f} s "
            f"(equal: {again == items}); justifiers {len(justifiers(items))}"
        )
        for item in items:
            if (
                item.id.startswith("gap:")
                or "no value known" in item.text
                or "n/a" in item.text
                or item.id.endswith(":coverage")
                or item.id.startswith("mnews:")
                or ":none:" in item.id
            ):
                print(f"  [{item.id}] {item.text[:300]}")
        events = [i for i in items if i.id.startswith("evt:")]
        for item in events:
            print(f"  [{item.id}] {item.text[:200]}")
        inputs = agent.prompt_inputs(AgentContext(view, inputs={"regime": state}))
        print(f"  sectors: {inputs['sectors']}")
        print(f"  blocked: {sorted(view.blocked)}")


if __name__ == "__main__":
    main()
