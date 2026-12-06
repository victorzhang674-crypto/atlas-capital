"""Offline replay of recorded research runs (Stage 36, plan D12).

A **recorded bundle** is a folder `stage-36-research-<ticker>-<date>/` of the fixtures folder
(`tests/fixtures/recorded` by default) holding:

- `bundle.json`: `symbol`, `as_of` and `upstream`, the fixture folder (relative to the fixtures
  folder) of each of the five analysts (keys `fundamental_analyst`, `technical_analyst`,
  `news_analyst`, `sentiment_analyst`, `quant_analyst`) and of the `debate`; optionally
  `lexicon_sample`, the committed excerpt of the sentiment lexicon (relative to the fixtures
  folder);
- the Director's own `lake/` (the slice it read: prices, events) and `llm_cache.jsonl`
  (`atlas llm cache export`).

Each analyst and the debate keep their recorded lake slice and cache from Stages 29-35;
`replay_team` copies each into a scratch folder, loads its cache, forces the cache to
`replay_only` and builds the real team on them: no key, no provider, no main lake. A call whose
prompt differs from the recorded one is a `CacheMiss` (an integrity error), never a live call.

`replay_config` and `replay_lake` are the helpers the Stage 29-35 recorded tests use.
"""

import json
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final

import pandas as pd

from atlas.agents.debate import DebateProtocol
from atlas.agents.director import ResearchDirector
from atlas.agents.memory import AgentMemory
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.core.clock import Clock
from atlas.core.config import AtlasConfig
from atlas.core.errors import AtlasError
from atlas.core.storage import Lake, get_database
from atlas.data.sentiment import Lexicon, build_lm_lexicon, load_lexicon
from atlas.data.view import DataView
from atlas.llm import LLMCache, build_gateway
from atlas.llm.cache import read_export
from atlas.orchestration.research_graph import ResearchTeam
from atlas.orchestration.team import (
    ANALYST_CLASSES,
    DayCache,
    ResearchAgent,
    analyst_slot,
    debate_slot,
    director_slot,
)
from atlas.quant.agent_inputs import QuantInputs
from atlas.quant.regime import RegimeState

REPO_ROOT: Final = Path(__file__).resolve().parents[3]
"""The repository root (this file is `src/atlas/orchestration/replay.py`)."""

FIXTURES: Final = REPO_ROOT / "tests" / "fixtures" / "recorded"
"""The default folder of recorded fixtures."""

BUNDLE_FILE: Final = "bundle.json"
BUNDLE_PREFIX: Final = "stage-36-research-"
DEBATE_KEY: Final = "debate"
LEXICON_FILE: Final = "lm_lexicon_sample.csv"
"""The lexicon `replay_team` builds from the bundle's excerpt, in its scratch folder."""


class ReplayError(AtlasError):
    """A recorded bundle is missing or malformed (the CLI exits 2)."""


def replay_config(lake: Path, mode: str = "replay_only") -> AtlasConfig:
    """The default settings with `lake` as the data lake and the LLM cache in `mode` (no
    secrets: `AtlasConfig` reads none by itself)."""
    return AtlasConfig.model_validate(
        {"data": {"lake_path": str(lake)}, "llm": {"cache": {"mode": mode}}}
    )


def replay_lake(root: Path, fixture: Path) -> Lake:
    """A writable copy of `fixture`'s `lake/` under `root`, with `fixture`'s recorded cache
    loaded."""
    target = root / "lake"
    shutil.copytree(fixture / "lake", target)
    lake = Lake(target)
    LLMCache(get_database(lake)).load(read_export(fixture / "llm_cache.jsonl"))
    return lake


def cache_only_lake(root: Path, cache: Path) -> Lake:
    """An empty lake under `root` holding only the recorded cache in `cache` (a fixture, like
    the debate's, that reads no market data)."""
    root.mkdir(parents=True)
    lake = Lake(root)
    LLMCache(get_database(lake)).load(read_export(cache))
    return lake


def bundle_name(symbol: str, as_of: date) -> str:
    """The folder name of the bundle of `symbol` on `as_of`."""
    return f"{BUNDLE_PREFIX}{symbol.lower()}-{as_of.isoformat()}"


@dataclass(frozen=True)
class Bundle:
    """A recorded bundle: its `directory`, the `symbol` and `as_of` it was recorded for, each
    analyst's fixture folder in `analysts` (roster order), the `debate` fixture folder and the
    sentiment `lexicon_sample` (`None` when the bundle has no sentiment analyst needs)."""

    directory: Path
    symbol: str
    as_of: date
    analysts: dict[str, Path]
    debate: Path
    lexicon_sample: Path | None


def _fail(directory: Path, why: str) -> ReplayError:
    return ReplayError(f"bundle {directory}: {why}")


def load_bundle(fixtures: Path, symbol: str, as_of: date) -> Bundle:
    """The bundle of `symbol` on `as_of` under `fixtures`; `ReplayError` when there is none or
    it is incomplete (a missing folder or file, a wrong symbol or date, an unknown analyst)."""
    directory = fixtures / bundle_name(symbol, as_of)
    manifest = directory / BUNDLE_FILE
    if not manifest.is_file():
        raise ReplayError(
            f"no recorded bundle for {symbol} on {as_of} in {fixtures} "
            f"(expected {directory.name}/{BUNDLE_FILE}); run without --replay to research it live"
        )
    try:
        raw: Any = json.loads(manifest.read_text(encoding="utf-8"))
        upstream: dict[str, str] = dict(raw["upstream"])
        recorded_symbol, recorded_day = str(raw["symbol"]), date.fromisoformat(raw["as_of"])
        sample = raw.get("lexicon_sample")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _fail(directory, f"{BUNDLE_FILE} cannot be read ({exc})") from exc
    if (recorded_symbol, recorded_day) != (symbol, as_of):
        raise _fail(directory, f"it was recorded for {recorded_symbol} on {recorded_day}")
    names = [cls.name for cls in ANALYST_CLASSES]
    missing = [key for key in (*names, DEBATE_KEY) if key not in upstream]
    unknown = [key for key in upstream if key not in (*names, DEBATE_KEY)]
    if missing or unknown:
        raise _fail(directory, f"upstream missing {missing}, unknown {unknown}")
    folders = {key: fixtures / value for key, value in upstream.items()}
    for key, folder in folders.items():
        if not (folder / "llm_cache.jsonl").is_file():
            raise _fail(directory, f"upstream {key}: no llm_cache.jsonl in {folder}")
    for needed in ("lake", "llm_cache.jsonl"):
        if not (directory / needed).exists():
            raise _fail(directory, f"no {needed}")
    lexicon = None if sample is None else fixtures / str(sample)
    if lexicon is not None and not lexicon.is_file():
        raise _fail(directory, f"lexicon_sample {lexicon} is not a file")
    return Bundle(
        directory=directory,
        symbol=symbol,
        as_of=as_of,
        analysts={name: folders[name] for name in names},
        debate=folders[DEBATE_KEY],
        lexicon_sample=lexicon,
    )


def replay_lexicon(bundle: Bundle, folder: Path) -> Lexicon | None:
    """The sentiment lexicon of the bundle's committed excerpt, written under `folder` (the
    licensed dictionary is never committed); `None` without an excerpt."""
    if bundle.lexicon_sample is None:
        return None
    path = folder / LEXICON_FILE
    build_lm_lexicon(pd.read_csv(bundle.lexicon_sample)).to_csv(path, index=False)
    return load_lexicon(path)


def replay_team(
    bundle: Bundle,
    work: Path,
    *,
    registry: ThesisRegistry | None = None,
    traces: TraceStore | None = None,
    memory: AgentMemory | None = None,
    clock: Clock | None = None,
) -> ResearchTeam:
    """The real research team replaying `bundle` from caches (module docstring): every
    analyst on its recorded lake slice (the technical analyst given the recorded regime, the
    quant analyst the recorded `QuantInputs`, as the graph's day inputs pass them), the debate
    on its recorded cache and the Director on the bundle's own lake. Scratch copies are made
    under `work`, which must not exist yet; `registry` defaults to a new in-memory one."""
    if work.exists():
        raise ReplayError(f"scratch folder {work} already exists")
    regime = RegimeState.model_validate_json(
        (bundle.analysts["technical_analyst"] / "regime.json").read_text(encoding="utf-8")
    )
    quant = QuantInputs.read(bundle.analysts["quant_analyst"] / "quant")
    day_regime: DayCache[RegimeState] = DayCache(lambda _day: regime, size=1, name="regime")
    day_quant: DayCache[QuantInputs] = DayCache(lambda _day: quant, size=1, name="quant")
    lexicon = replay_lexicon(bundle, _scratch(work))
    analysts = {}
    for cls in ANALYST_CLASSES:
        lake = replay_lake(work / cls.name, bundle.analysts[cls.name])
        config = replay_config(lake.root)
        gateway = build_gateway(config, lake=lake)
        extra = {"lexicon": lexicon} if cls.name == "sentiment_analyst" and lexicon else {}

        def view_for(
            day: date, lake: Lake = lake, config: AtlasConfig = config, extra: Any = extra
        ) -> DataView:
            return DataView(lake, day, config, **extra)

        agent: ResearchAgent = cls(gateway, config=config, traces=traces, clock=clock)
        analysts[cls.name] = analyst_slot(
            agent,
            view_for,
            regime=day_regime if cls.name == "technical_analyst" else None,
            quant=day_quant if cls.name == "quant_analyst" else None,
            memory=memory,
        )
    debate_lake = cache_only_lake(work / "debate", bundle.debate / "llm_cache.jsonl")
    debate_config = replay_config(debate_lake.root)
    protocol = DebateProtocol(
        build_gateway(debate_config, lake=debate_lake),
        config=debate_config,
        traces=traces,
        clock=clock,
    )
    director_lake = replay_lake(work / "director", bundle.directory)
    director_config = replay_config(director_lake.root)
    director_extra: dict[str, Any] = {"lexicon": lexicon} if lexicon else {}
    director = ResearchDirector(
        build_gateway(director_config, lake=director_lake),
        config=director_config,
        traces=traces,
        clock=clock,
    )
    return ResearchTeam(
        analysts=analysts,
        debate=debate_slot(
            protocol, lambda day: DataView(debate_lake, day, debate_config), memory=memory
        ),
        director=director_slot(
            director,
            lambda day: DataView(director_lake, day, director_config, **director_extra),
            registry if registry is not None else ThesisRegistry(clock=clock),
            memory=memory,
            config=director_config,
        ),
    )


def replay_view(work: Path, day: date) -> DataView:
    """A view at `day` of the Director's scratch lake that `replay_team(..., work)` made: the
    market data the Director and the kill criteria read in the replay, with the bundle's
    lexicon excerpt when it has one (scoring news always loads a lexicon; the stored scores
    then override it), as the Director's own view had."""
    lake = Lake(work / "director" / "lake")
    sample = work / LEXICON_FILE
    extra: dict[str, Any] = {"lexicon": load_lexicon(sample)} if sample.is_file() else {}
    return DataView(lake, day, replay_config(lake.root), **extra)


def _scratch(work: Path) -> Path:
    work.mkdir(parents=True)
    return work


__all__ = [
    "BUNDLE_FILE",
    "FIXTURES",
    "REPO_ROOT",
    "Bundle",
    "ReplayError",
    "bundle_name",
    "cache_only_lake",
    "load_bundle",
    "replay_config",
    "replay_lake",
    "replay_lexicon",
    "replay_team",
    "replay_view",
]
