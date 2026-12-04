"""Stage 35 Task 8: where transcripts go (plan D7): the lake database's native `debates` table
and the in-memory store, the protocol saving each finished debate (and nothing when it fails)."""

import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agent_helpers import StepClock
from debate_world import DAY, default_entries, transcript

from atlas.agents.debate.scoring import score_entries
from atlas.agents.debate.store import DebateStore, StoredDebate, debate_from_row, debate_row
from atlas.core.errors import DataError
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.storage.db import DEBATES_COLUMNS, DEBATES_TABLE, Database
from atlas.core.types import DebateRole

T0 = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def scored(ticker: str = "AAPL") -> object:
    entries = default_entries()
    s = score_entries(entries, 0.25, red_team_target=DebateRole.BULL)
    t = transcript(entries, s.bull_points, s.bear_points, red_team_target=DebateRole.BULL)
    return t.model_copy(update={"ticker": ticker})


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(Lake(tmp_path / "lake", registry=DEFAULT_REGISTRY.copy()))
    yield db  # type: ignore[misc]
    db.close()


def test_the_row_and_back() -> None:
    t = scored()
    stored = StoredDebate(debate_id="01J", run_id="run-1", created_at=T0, transcript=t)  # type: ignore[arg-type]
    row = debate_row(stored)
    assert tuple(row) == DEBATES_COLUMNS
    assert row["ticker"] == "AAPL" and row["as_of"] == DAY and row["turns"] == 7
    assert row["red_team_target"] == "BULL" and row["early_stop_round"] is None
    assert (row["balance"], row["bull_points"], row["bear_points"]) == (0.0, 1, 1)
    assert debate_from_row(row) == stored


def test_the_memory_store(tmp_path: Path) -> None:
    store = DebateStore(clock=StepClock(T0))
    first = store.save(scored("AAPL"), run_id="run-1")  # type: ignore[arg-type]
    second = store.save(scored("MSFT"), run_id=None)  # type: ignore[arg-type]
    assert first.debate_id != second.debate_id
    assert (first.created_at, second.created_at) == (T0, T0.replace(second=1))
    assert store.debates() == (first, second)
    assert store.debates("MSFT") == (second,)
    assert store.debates("XYZ") == ()


def test_the_database_store_round_trip(database: Database) -> None:
    store = DebateStore(database, clock=StepClock(T0))
    first = store.save(scored("AAPL"), run_id="run-1")  # type: ignore[arg-type]
    second = store.save(scored("MSFT"), run_id=None)  # type: ignore[arg-type]
    assert DebateStore(database).debates() == (first, second)
    assert DebateStore(database).debates("AAPL") == (first,)
    frame = database.query(f"SELECT ticker, balance, turns FROM {DEBATES_TABLE} ORDER BY ticker")
    assert frame.to_dict(orient="records") == [
        {"ticker": "AAPL", "balance": 0.0, "turns": 7},
        {"ticker": "MSFT", "balance": 0.0, "turns": 7},
    ]


def test_a_debate_with_no_red_team_target_round_trips(database: Database) -> None:
    # Mutation (Task 13): a tie after the exchange leaves the red team attacking both sides
    # (`red_team_target` None); such a transcript is stored and read back unchanged, and the
    # database gives back a plain `datetime`, not a pandas `Timestamp`.
    entries = default_entries()
    s = score_entries(entries, 0.25, red_team_target=None)
    t = transcript(entries, s.bull_points, s.bear_points, red_team_target=None)
    row = debate_row(StoredDebate("01J", None, T0, t))
    assert row["red_team_target"] is None
    assert debate_from_row(row) == StoredDebate("01J", None, T0, t)
    saved = DebateStore(database, clock=StepClock(T0)).save(t, run_id=None)
    (back,) = DebateStore(database).debates()
    assert back == saved and back.transcript.red_team_target is None
    assert type(back.created_at) is datetime and back.created_at == T0


def test_a_duplicate_record_id_is_refused(database: Database) -> None:
    row = debate_row(StoredDebate("01J", None, T0, scored()))  # type: ignore[arg-type]
    assert database.insert_debates([row]) == 1
    with pytest.raises(DataError, match="debates"):
        database.insert_debates([row])
    assert database.insert_debates([]) == 0


def test_rows_must_have_exactly_the_columns(database: Database) -> None:
    row = debate_row(StoredDebate("01J", None, T0, scored()))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="columns"):
        database.insert_debates([{**row, "extra": 1}])
    with pytest.raises(ValueError, match="columns"):
        database.insert_debates([{k: v for k, v in row.items() if k != "balance"}])


def test_the_memory_store_is_thread_safe() -> None:
    store = DebateStore(clock=StepClock(T0))
    t = scored()
    workers = [
        threading.Thread(target=lambda: [store.save(t, run_id=None) for _ in range(50)])  # type: ignore[arg-type]
        for _ in range(8)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert len(store.debates()) == 400
    assert len({s.debate_id for s in store.debates()}) == 400
