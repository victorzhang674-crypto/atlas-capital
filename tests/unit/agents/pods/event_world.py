"""A small earnings world for the Stage 40 Event-Driven tests (PM and pod).

The equities of the Stage 38 pod world (`pod_world`: eight S&P 500 names, 300 sessions of
prices ending the session before `DAY`, plus the outsider ZZZ) with:

- **upcoming earnings** (scheduled `yahoo` rows, known from 2024-04-01): AAPL 2024-05-08 AMC
  (reaction 05-09), MSFT 2024-05-06 BMO (reaction 05-06), BAC 2024-05-15 BMO;
- an **estimated** NVDA date: its actual 8-K of 2023-05-10 AMC plus 52 weeks = 2024-05-08 AMC
  (reaction 05-09, earliest 05-06 and latest 05-14 with the 3-session margin);
- **reactions** (`earnings_reactions`, CAR as simple-return fractions): JPM +6% two sessions old
  and BAC -4% five sessions old at `DAY` (live PEAD: post-event candidates), XOM +1% (PEAD
  confidence 0.197, under the 0.2 floor), PFE -5% (a short drift, but PFE is not shortable),
  and old reactions of NVDA (|CAR| 8%), AAPL (mean 4.5%) and MSFT (mean 1.5%) that rank the
  pre-event names NVDA, AAPL, MSFT;
- PFE's `is_shortable` false;
- two **news** articles on JPM (none on BAC).

The light research path is the real Stage 40 graph (`build_light_research_graph`) on three
fake analysts (`light_graph`), so a symbol can be made to fail, to come back low quality or
to raise an integrity error. The PM answers come from FakeLLM, fixed (`draft`) or read off the
prompt (`answer_from_prompt`)."""

import re
import sys
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

_DATA = str(Path(__file__).resolve().parents[2] / "data")
if _DATA not in sys.path:
    sys.path.append(_DATA)

from pod_world import SECTORS, build_pod_world  # noqa: E402
from view_helpers import CAL  # noqa: E402

from atlas.agents.pods.base import PodBook  # noqa: E402
from atlas.agents.pods.event_driven import (  # noqa: E402
    EventAction,
    EventDecision,
    EventDraft,
    EventDrivenPod,
    EventPM,
    EventSide,
)
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.config import AtlasConfig  # noqa: E402
from atlas.core.errors import DataError, LookAheadError  # noqa: E402
from atlas.core.pit import bar_available_at  # noqa: E402
from atlas.core.storage import Lake  # noqa: E402
from atlas.core.types import AnalystReport, Direction, Signal  # noqa: E402
from atlas.core.types.instruments import AssetClass, Instrument  # noqa: E402
from atlas.data.events import EVENT_COLUMNS  # noqa: E402
from atlas.data.events.reactions import REACTION_COLUMNS  # noqa: E402
from atlas.data.news import RAW_COLUMNS, normalize_news  # noqa: E402
from atlas.data.reference import instruments_frame  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.llm.schemas import ProviderRequest  # noqa: E402
from atlas.orchestration.light_research import (  # noqa: E402
    LIGHT_ANALYSTS,
    LightResearchGraph,
    LightTeam,
    build_light_research_graph,
)
from atlas.orchestration.research_graph import AnalystResult, ResearchTask  # noqa: E402

DAY = date(2024, 5, 1)
"""The first decision day (a Wednesday)."""

POD = "event_driven"
AGENT = "event_driven_pm"
CONFIG = AtlasConfig()
NOT_SHORTABLE = "PFE"
KNOWN = datetime(2024, 4, 1, tzinfo=UTC)
"""When the scheduled dates became known."""


def _event(
    symbol: str, day: date, tod: str, source: str = "yahoo", time: datetime | None = None
) -> dict[str, Any]:
    return {
        "event_id": f"{source}-{symbol}-{day.isoformat()}",
        "symbol": symbol,
        "event_type": "earnings",
        "event_date": day,
        "event_time": time,
        "time_of_day": tod,
        "source": source,
        "available_at": time if time is not None else KNOWN,
    }


def events_frame() -> pd.DataFrame:
    """The `events` rows (module docstring)."""
    rows = [
        _event("AAPL", date(2024, 5, 8), "AMC"),
        _event("MSFT", date(2024, 5, 6), "BMO"),
        _event("BAC", date(2024, 5, 15), "BMO"),
        _event(
            "NVDA",
            date(2023, 5, 10),
            "AMC",
            source="sec_8k",
            time=datetime(2023, 5, 10, 20, 30, tzinfo=UTC),
        ),
    ]
    frame = pd.DataFrame(rows, columns=list(EVENT_COLUMNS))
    for col in ("event_time", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True).dt.as_unit("us")
    return frame


def window_end(age: int, day: date = DAY) -> date:
    """The reaction window end whose reaction is `age` sessions old at decision `day`."""
    return CAL.offset(day, -(age + 1))


def reaction(symbol: str, n: int, end: date, car: float) -> dict[str, Any]:
    """One `earnings_reactions` row: a 3-session window ending `end`, CAR `car`, known after
    the close of `end`."""
    start = CAL.offset(end, -2)
    return {
        "symbol": symbol,
        "event_id": f"r-{symbol}-{n}",
        "event_time": datetime.combine(CAL.prev_session(start), datetime.min.time(), UTC),
        "reaction_date": start,
        "window_end": end,
        "gap_return": car / 2,
        "oc_return": car / 4,
        "oc_abnormal": car / 4,
        "car": car,
        "benchmark": "SPY",
        "available_at": bar_available_at(end, CAL),
    }


def reactions_frame() -> pd.DataFrame:
    """The `earnings_reactions` rows (module docstring)."""
    rows = [
        reaction("JPM", 1, window_end(2), 0.06),
        reaction("BAC", 1, window_end(5), -0.04),
        reaction("XOM", 1, window_end(1), 0.01),
        reaction("PFE", 1, window_end(3), -0.05),
        reaction("NVDA", 1, date(2023, 5, 15), 0.08),
        *(
            reaction("AAPL", k, window_end(70 + 63 * k), car)
            for k, car in enumerate((0.05, -0.04, 0.06, -0.03))
        ),
        reaction("MSFT", 1, window_end(75), 0.01),
        reaction("MSFT", 2, window_end(140), -0.02),
    ]
    frame = pd.DataFrame(rows, columns=list(REACTION_COLUMNS))
    for col in ("event_time", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True).dt.as_unit("us")
    return frame


def news_frame() -> pd.DataFrame:
    """The `news` rows: two JPM stories before `DAY`."""
    rows = [
        {
            "article_id": f"alpaca-jpm{k}",
            "published_at": datetime(2024, 4, 29, 13 + k, tzinfo=UTC),
            "updated_at": None,
            "provider": "alpaca",
            "source": "benzinga",
            "headline": headline,
            "summary": "",
            "url": f"https://news.example/jpm{k}",
            "symbols": ["JPM"],
        }
        for k, headline in enumerate(
            ("JPM beats on trading revenue", "JPM raises net interest income guidance")
        )
    ]
    return normalize_news(pd.DataFrame(rows, columns=list(RAW_COLUMNS)))


def build_event_world(root: Path) -> Lake:
    """The lake (module docstring)."""
    lake = build_pod_world(root)
    lake.write_table("news", news_frame(), mode="upsert")
    lake.write_table("events", events_frame(), mode="upsert")
    lake.write_table("earnings_reactions", reactions_frame(), mode="upsert")
    instruments = instruments_frame(
        [
            Instrument(
                symbol=s,
                asset_class=AssetClass.EQUITY,
                name=f"{s} Inc",
                sector=sector,
                is_shortable=s != NOT_SHORTABLE,
            )
            for s, sector in {**SECTORS, "ZZZ": "Utilities"}.items()
        ]
    )
    lake.write_table("instruments", instruments, mode="upsert")
    return lake


# --- the light research path ------------------------------------------------------------------


def light_report(symbol: str, analyst: str, day: date) -> AnalystReport:
    """A valid report on `symbol` by `analyst`."""
    return AnalystReport(
        ticker=symbol,
        as_of=day,
        analyst=analyst,
        summary=f"{analyst} sees {symbol} beating estimates",
        signals=(
            Signal(name="setup", direction=Direction.LONG, strength=0.6, evidence_ids=("e1",)),
        ),
        risks=(f"{symbol} guidance risk",),
        confidence=0.6,
    )


class LightSpy:
    """Fake light analysts: `fail` symbols raise `DataError` (the symbol is dropped),
    `integrity` symbols raise `LookAheadError`, `low` symbols come back low quality from the
    news analyst. `calls` records (analyst, symbol, day)."""

    def __init__(
        self,
        *,
        fail: Collection[str] = (),
        integrity: Collection[str] = (),
        low: Collection[str] = (),
    ) -> None:
        self.fail, self.integrity, self.low = set(fail), set(integrity), set(low)
        self.calls: list[tuple[str, str, date]] = []

    def analyst(self, name: str) -> Callable[[ResearchTask], AnalystResult]:
        def run(task: ResearchTask) -> AnalystResult:
            self.calls.append((name, task.symbol, task.as_of))
            if task.symbol in self.integrity:
                raise LookAheadError(f"{task.symbol}: data after the cutoff")
            if task.symbol in self.fail:
                raise DataError(f"{task.symbol}: no news today")
            low = task.symbol in self.low and name == "news_analyst"
            return AnalystResult(light_report(task.symbol, name, task.as_of), low_quality=low)

        return run

    def graph(self) -> LightResearchGraph:
        """The real light graph on these analysts."""
        team = LightTeam(analysts={n: self.analyst(n) for n in LIGHT_ANALYSTS})
        return build_light_research_graph(team, max_concurrency=4)

    def symbols(self) -> set[str]:
        """The symbols researched (a set: the graph researches them in parallel, so the call
        order is not fixed)."""
        return {s for _, s, _ in self.calls}


# --- the PM and the pod -----------------------------------------------------------------------


def event_pm(fake: FakeLLM, config: AtlasConfig = CONFIG, **kwargs: Any) -> EventPM:
    """The PM agent on `fake`."""
    kwargs.setdefault("traces", TraceStore())
    return EventPM(LLMGateway(fake, config), config=config, **kwargs)


def event_pod(
    fake: FakeLLM,
    config: AtlasConfig = CONFIG,
    *,
    spy: LightSpy | None = None,
    book: Mapping[str, float] | None = None,
    book_day: date = DAY,
    **kwargs: Any,
) -> EventDrivenPod:
    """The pod with its PM on `fake`, the light graph of `spy` (a fresh one when not given)
    and, when given, a pod book dated `book_day`."""
    light = (spy if spy is not None else LightSpy()).graph()
    return EventDrivenPod(
        POD,
        config.pods[POD],
        event_pm(fake, config),
        pead=config.quant.alpha.pead,
        light=light,
        book=PodBook(POD, book_day, dict(book)) if book is not None else None,
        **kwargs,
    )


def ed(
    ticker: str,
    action: EventAction = EventAction.OPEN,
    side: EventSide | None = None,
    conviction: float = 0.8,
    *,
    cite: str | None = None,
) -> EventDecision:
    """A decision on `ticker` citing its event item."""
    return EventDecision(
        ticker=ticker,
        action=action,
        side=side,
        conviction=conviction,
        reason=f"Why {ticker}.",
        evidence_ids=(cite or f"event:{ticker}",),
    )


def draft(*decisions: EventDecision, rationale: str = "The book [E:pod:pnl].") -> EventDraft:
    """A PM answer."""
    return EventDraft(decisions=decisions, rationale=rationale)


_LINE = re.compile(r"^- ([A-Z][A-Z0-9.]*) \((live trade|pre-event|post-event)\)", re.M)


def listed(request: ProviderRequest) -> dict[str, str]:
    """The names a PM request lists: symbol -> `live trade`, `pre-event` or `post-event`."""
    return {m.group(1): m.group(2) for m in _LINE.finditer(request.messages[1].content)}


def answer_from_prompt(
    opens: Mapping[str, EventSide | None], *, exits: Collection[str] = (), conviction: float = 1.0
) -> Callable[[ProviderRequest], EventDraft]:
    """A FakeLLM answer that decides every listed name: OPEN the names of `opens` (with their
    side; `None` for a drift trade's own), SKIP the other candidates, HOLD live trades except
    `exits`."""

    def answer(request: ProviderRequest) -> EventDraft:
        decisions = []
        for symbol, kind in listed(request).items():
            if kind == "live trade":
                action = EventAction.EXIT if symbol in exits else EventAction.HOLD
                decisions.append(ed(symbol, action, conviction=0.0))
            elif symbol in opens:
                decisions.append(ed(symbol, EventAction.OPEN, opens[symbol], conviction))
            else:
                decisions.append(ed(symbol, EventAction.SKIP, conviction=0.0))
        return draft(*decisions)

    return answer
