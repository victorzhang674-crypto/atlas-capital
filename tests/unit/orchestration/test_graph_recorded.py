"""Stage 35 acceptance (brief): the full debate runs offline from fixtures, inside the research
graph. The five analysts are replayed from their own recorded Stage 29-34 fixtures (each its
own lake slice and LLM cache; the technical analyst given the recorded regime, the quant analyst
the recorded `QuantInputs`, as the graph's day inputs pass them), the debate from the Stage 35
fixture, the director is the Stage 28 stub: the graph publishes the five reports, the transcript
with its balance, and a thesis, with no main lake, no key and no provider call."""

import sys
from datetime import date
from pathlib import Path

import pytest

_UNIT = Path(__file__).resolve().parents[1]
for _path in (_UNIT / "agents" / "research", _UNIT / "agents" / "debate"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

import recorded_quant  # noqa: E402
import recorded_sentiment  # noqa: E402
import recorded_technical  # noqa: E402
from recorded import replay_config, replay_lake  # noqa: E402
from recorded_debate import (  # noqa: E402
    AS_OF,
    SOURCES,
    SYMBOL,
    criterion,
    debate_replay_lake,
    expected_transcript,
    recorded_reports,
)

from atlas.agents.debate import DebateProtocol  # noqa: E402
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.types import InvestmentThesis  # noqa: E402
from atlas.data.view import DataView  # noqa: E402
from atlas.llm import build_gateway  # noqa: E402
from atlas.llm.providers.offline import OfflineProvider  # noqa: E402
from atlas.orchestration import ResearchTeam, build_research_graph  # noqa: E402
from atlas.orchestration.stubs import stub_director  # noqa: E402
from atlas.orchestration.team import (  # noqa: E402
    ANALYST_CLASSES,
    RESEARCH_ANALYSTS,
    DayCache,
    analyst_slot,
    debate_slot,
)


def test_the_research_graph_runs_the_recorded_analysts_and_debate_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    traces = TraceStore()
    lexicon = recorded_sentiment.replay_lexicon(tmp_path)
    regime_calls: list[date] = []
    quant_calls: list[date] = []

    def regime(day: date) -> object:
        regime_calls.append(day)
        return recorded_technical.recorded_regime()

    def quant(day: date) -> object:
        quant_calls.append(day)
        return recorded_quant.recorded_inputs()

    day_regime = DayCache(regime, size=1, name="regime")
    day_quant = DayCache(quant, size=1, name="quant")
    providers = []
    analysts = {}
    for cls in ANALYST_CLASSES:
        lake = replay_lake(tmp_path / cls.name, SOURCES[cls.name])
        config = replay_config(lake.root)
        gateway = build_gateway(config, lake=lake)
        providers.append(gateway.provider)
        extra = {"lexicon": lexicon} if cls.name == "sentiment_analyst" else {}

        def view_for(day: date, lake=lake, config=config, extra=extra) -> DataView:
            return DataView(lake, day, config, **extra)

        analysts[cls.name] = analyst_slot(
            cls(gateway, config=config, traces=traces),
            view_for,
            regime=day_regime if cls.name == "technical_analyst" else None,
            quant=day_quant if cls.name == "quant_analyst" else None,
        )
    debate_lake = debate_replay_lake(tmp_path)
    debate_config = replay_config(debate_lake.root)
    debate_gateway = build_gateway(debate_config, lake=debate_lake)
    providers.append(debate_gateway.provider)
    protocol = DebateProtocol(debate_gateway, config=debate_config, traces=traces)
    team = ResearchTeam(
        analysts=analysts,
        debate=debate_slot(protocol, lambda day: DataView(debate_lake, day, debate_config)),
        director=stub_director,
    )
    assert all(isinstance(p, OfflineProvider) for p in providers)

    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": AS_OF, "research_queue": [SYMBOL]}
    )

    assert not state.get("errors")
    reports = state["reports"][SYMBOL]
    assert tuple(reports) == RESEARCH_ANALYSTS
    assert reports == recorded_reports()  # every analyst's recorded report, replayed
    assert [type(r) for r in reports.values()] == [cls.output_schema for cls in ANALYST_CLASSES]
    transcript = state["debates"][SYMBOL]
    assert transcript == expected_transcript()
    assert -1.0 <= transcript.balance <= 1.0
    assert criterion(transcript)["met"]
    thesis = state["theses"][SYMBOL]
    assert isinstance(thesis, InvestmentThesis)
    assert (thesis.ticker, thesis.as_of) == (SYMBOL, AS_OF)
    assert regime_calls == quant_calls == [AS_OF]
    runs = traces.traces()
    assert len(runs) == len(ANALYST_CLASSES) + len(transcript.entries)
    assert all(run.cost_usd == 0.0 and run.cache_hits == run.llm_calls for run in runs)
