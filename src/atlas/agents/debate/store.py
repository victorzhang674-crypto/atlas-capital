"""Where debate transcripts go (Stage 35, plan D7): the lake database's native `debates`
table, or memory without one (unit tests, one-off scripts). Thread-safe."""

import threading
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from ulid import ULID

from atlas.core.clock import Clock, LiveClock
from atlas.core.storage.db import DEBATES_TABLE, Database
from atlas.core.types import DebateTranscript


@dataclass(frozen=True)
class StoredDebate:
    """One stored transcript: its record id, the run that made it (`None` outside a run) and
    when it was stored (UTC)."""

    debate_id: str
    run_id: str | None
    created_at: datetime
    transcript: DebateTranscript


def debate_row(stored: StoredDebate) -> dict[str, Any]:
    """The `debates` row of `stored` (`atlas.core.storage.db.DEBATES_COLUMNS`)."""
    t = stored.transcript
    return {
        "debate_id": stored.debate_id,
        "run_id": stored.run_id,
        "ticker": t.ticker,
        "as_of": t.as_of,
        "balance": t.balance,
        "bull_points": t.bull_points,
        "bear_points": t.bear_points,
        "red_team_target": None if t.red_team_target is None else t.red_team_target.value,
        "early_stop_round": t.early_stop_round,
        "turns": len(t.entries),
        "transcript_json": t.model_dump_json(),
        "created_at": stored.created_at,
    }


def debate_from_row(row: Mapping[Hashable, Any]) -> StoredDebate:
    """The `StoredDebate` of a `debates` row (the transcript is rebuilt from its JSON)."""
    created = row["created_at"]
    if hasattr(created, "to_pydatetime"):
        created = created.to_pydatetime()
    return StoredDebate(
        debate_id=row["debate_id"],
        run_id=row["run_id"],
        created_at=created,
        transcript=DebateTranscript.model_validate_json(row["transcript_json"]),
    )


class DebateStore:
    """Stores transcripts in `database`'s `debates` table, or in memory without one."""

    def __init__(self, database: Database | None = None, *, clock: Clock | None = None) -> None:
        self._database = database
        self._clock: Clock = clock or LiveClock()
        self._lock = threading.Lock()
        self._stored: list[StoredDebate] = []

    def save(self, transcript: DebateTranscript, *, run_id: str | None) -> StoredDebate:
        """Store `transcript` (made in run `run_id`) under a new record id."""
        # A record id, not a decision: random even under a seeded id source (as `agent_runs`).
        stored = StoredDebate(
            debate_id=str(ULID()),
            run_id=run_id,
            created_at=self._clock.now(),
            transcript=transcript,
        )
        if self._database is not None:
            self._database.insert_debates([debate_row(stored)])
        else:
            with self._lock:
                self._stored.append(stored)
        return stored

    def debates(self, ticker: str | None = None) -> tuple[StoredDebate, ...]:
        """Stored transcripts, optionally of one `ticker` only: in the order saved (in memory)
        or by `created_at`, then record id (in the database)."""
        if self._database is None:
            with self._lock:
                found = tuple(self._stored)
            if ticker is None:
                return found
            return tuple(s for s in found if s.transcript.ticker == ticker)
        where, params = ("WHERE ticker = ?", [ticker]) if ticker is not None else ("", [])
        frame = self._database.query(
            f"SELECT * FROM {DEBATES_TABLE} {where} ORDER BY created_at, debate_id", params
        )
        rows = frame.astype(object).where(frame.notna(), None).to_dict(orient="records")
        return tuple(debate_from_row(row) for row in rows)


__all__ = ["DebateStore", "StoredDebate", "debate_from_row", "debate_row"]
