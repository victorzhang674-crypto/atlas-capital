"""The thesis registry (Stage 36, plan D3): every `InvestmentThesis` the Research Director
publishes, its versions and its lifecycle, in the lake database's native `theses` table (or in
memory without a database: unit tests, one-off scripts). Thread-safe.

**Rows.** The table is append-only: one row per thesis version (`seq` 0, event `published`)
and one per change of it (`seq` 1, 2, ...: `review`, `invalidated`, `expired`, `closed`). A row
holds the whole thesis as it stood (its `status` included), the entry day and price, the next
review (`review_due`, `review_reason`), the day the row's event applies to (`event_day`: the
decision day, not the wall clock) and the wall-clock `created_at` from the injected clock.

**Versions.** A thesis keeps its id while it lives. Publishing a thesis on a ticker whose
latest thesis is ACTIVE adds version n + 1 under the old id (the id the model's thesis carried
is dropped) and keeps the entry day and price of version 1 (the position was entered once:
drawdowns are measured from that entry); on a ticker with no thesis, or whose latest is
finished, it starts version 1 under the thesis' own id. Publishing the same ticker and day
twice returns the stored thesis (a graph resumed after a kill writes nothing new); a day
older than the stored one is refused.

**Lifecycle.** ACTIVE moves to INVALIDATED, CLOSED or EXPIRED and never back: a change of a
finished thesis is a `ThesisError`. `set_review` marks an ACTIVE thesis due for review without
changing its status. Predictions the director emitted for a version go in `thesis_predictions`
(`add_prediction`, once per prediction id) for Stage 53, which owns their scoring.
"""

import math
import threading
from collections.abc import Hashable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import pandas as pd

from atlas.agents.thesis.kill_criteria import check_for_direction, parse_criterion
from atlas.core.clock import Clock, LiveClock
from atlas.core.errors import ThesisError
from atlas.core.storage.db import (
    THESES_COLUMNS,
    THESES_TABLE,
    THESIS_PREDICTIONS_COLUMNS,
    THESIS_PREDICTIONS_TABLE,
    Database,
)
from atlas.core.types import InvestmentThesis, Prediction, ThesisStatus

FINISHED = (ThesisStatus.INVALIDATED, ThesisStatus.CLOSED, ThesisStatus.EXPIRED)
"""The states a thesis can end in; none can be left."""


@dataclass(frozen=True)
class ThesisRecord:
    """One registry row: the `thesis` as it stood after `event` (`published`, `review`,
    `invalidated`, `expired`, `closed`) on `day`, version `version`, change number `seq`."""

    thesis: InvestmentThesis
    version: int
    seq: int
    event: str
    day: date
    entry_day: date
    entry_price: float
    review_due: date | None
    review_reason: str | None
    note: str
    run_id: str | None
    created_at: datetime

    @property
    def status(self) -> ThesisStatus:
        """The thesis' status after this row."""
        return self.thesis.status


def thesis_row(record: ThesisRecord) -> dict[str, Any]:
    """The `theses` row of `record` (`atlas.core.storage.db.THESES_COLUMNS`)."""
    t = record.thesis
    return {
        "thesis_id": t.id,
        "version": record.version,
        "seq": record.seq,
        "ticker": t.ticker,
        "as_of": t.as_of,
        "status": t.status.value,
        "event": record.event,
        "event_day": record.day,
        "entry_day": record.entry_day,
        "entry_price": record.entry_price,
        "review_due": record.review_due,
        "review_reason": record.review_reason,
        "note": record.note,
        "thesis_json": t.model_dump_json(),
        "run_id": record.run_id,
        "created_at": record.created_at,
    }


def _plain(value: Any) -> Any:
    """A value of a `_records` row as a plain Python one: the pandas `Timestamp` of a
    TIMESTAMPTZ column becomes a `datetime`. `_records` has already turned missing values into
    `None`, and DATE columns arrive as `date`s."""
    return value.to_pydatetime() if isinstance(value, pd.Timestamp) else value


def thesis_from_row(row: Mapping[Hashable, Any]) -> ThesisRecord:
    """The `ThesisRecord` of a `theses` row (the thesis is rebuilt from its JSON)."""
    return ThesisRecord(
        thesis=InvestmentThesis.model_validate_json(row["thesis_json"]),
        version=int(row["version"]),
        seq=int(row["seq"]),
        event=str(row["event"]),
        day=_plain(row["event_day"]),
        entry_day=_plain(row["entry_day"]),
        entry_price=float(row["entry_price"]),
        review_due=_plain(row["review_due"]),
        review_reason=_plain(row["review_reason"]),
        note=str(row["note"]),
        run_id=_plain(row["run_id"]),
        created_at=_plain(row["created_at"]),
    )


def _records(frame: Any) -> list[dict[Hashable, Any]]:
    return list(frame.astype(object).where(frame.notna(), None).to_dict(orient="records"))


def _known(rows: list[ThesisRecord], as_of: date | None) -> list[ThesisRecord]:
    """`rows` whose day is on or before `as_of` (all of them when `as_of` is `None`)."""
    return rows if as_of is None else [r for r in rows if r.day <= as_of]


class ThesisRegistry:
    """Stores theses in `database`'s `theses` and `thesis_predictions` tables, or in memory
    without one (see the module docstring)."""

    def __init__(self, database: Database | None = None, *, clock: Clock | None = None) -> None:
        self._database = database
        self._clock: Clock = clock or LiveClock()
        self._lock = threading.RLock()
        self._rows: list[ThesisRecord] = []
        self._predictions: list[tuple[str, int, Prediction]] = []

    # --- reading --------------------------------------------------------------------------------

    def _read(
        self, *, ticker: str | None = None, thesis_id: str | None = None
    ) -> list[ThesisRecord]:
        """The rows of `ticker` and/or `thesis_id` (all when neither), ordered by thesis,
        version and change."""
        if self._database is None:
            with self._lock:
                rows = list(self._rows)
            found = [
                r
                for r in rows
                if (ticker is None or r.thesis.ticker == ticker)
                and (thesis_id is None or r.thesis.id == thesis_id)
            ]
            return sorted(found, key=lambda r: (r.thesis.id, r.version, r.seq))
        clauses, params = [], []
        for column, value in (("ticker", ticker), ("thesis_id", thesis_id)):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        frame = self._database.query(
            f"SELECT * FROM {THESES_TABLE} {where} ORDER BY thesis_id, version, seq", params
        )
        return [thesis_from_row(row) for row in _records(frame)]

    def current(self, ticker: str, *, as_of: date | None = None) -> ThesisRecord | None:
        """The latest row of the latest thesis of `ticker`, or `None`. With `as_of`, only rows
        whose day (`event_day`) is on or before it count: the registry as it stood on that
        decision day (a replayed registry may hold later rows)."""
        with self._lock:
            rows = _known(self._read(ticker=ticker), as_of)
        return max(rows, key=lambda r: (r.thesis.as_of, r.version, r.seq), default=None)

    def for_day(self, ticker: str, as_of: date) -> ThesisRecord | None:
        """The latest row of the thesis version of `ticker` written for decision day `as_of`,
        or `None`: what a resumed run finds when its thesis was already published."""
        with self._lock:
            rows = [r for r in self._read(ticker=ticker) if r.thesis.as_of == as_of]
        return max(rows, key=lambda r: (r.version, r.seq), default=None)

    def get(self, thesis_id: str) -> ThesisRecord | None:
        """The latest row of thesis `thesis_id`, or `None` when it is unknown."""
        with self._lock:
            rows = self._read(thesis_id=thesis_id)
        return max(rows, key=lambda r: (r.version, r.seq), default=None)

    def history(self, thesis_id: str) -> tuple[ThesisRecord, ...]:
        """Every row of thesis `thesis_id`, oldest first (empty when it is unknown)."""
        with self._lock:
            return tuple(self._read(thesis_id=thesis_id))

    def active(
        self, ticker: str | None = None, *, as_of: date | None = None
    ) -> tuple[ThesisRecord, ...]:
        """The current row of every ticker (or of `ticker` only) whose thesis is ACTIVE,
        ordered by ticker. With `as_of`, only rows whose day is on or before it count."""
        with self._lock:
            rows = _known(self._read(ticker=ticker) if ticker else self._read(), as_of)
        latest: dict[str, ThesisRecord] = {}
        for row in rows:
            held = latest.get(row.thesis.ticker)
            if held is None or (row.thesis.as_of, row.version, row.seq) > (
                held.thesis.as_of,
                held.version,
                held.seq,
            ):
                latest[row.thesis.ticker] = row
        return tuple(latest[t] for t in sorted(latest) if latest[t].status is ThesisStatus.ACTIVE)

    # --- writing --------------------------------------------------------------------------------

    def _append(self, record: ThesisRecord) -> ThesisRecord:
        if self._database is not None:
            self._database.insert_theses([thesis_row(record)])
        else:
            self._rows.append(record)
        return record

    def publish(
        self,
        thesis: InvestmentThesis,
        *,
        entry_price: float,
        entry_day: date,
        review_due: date | None,
        run_id: str | None,
        note: str = "",
    ) -> ThesisRecord:
        """Store `thesis` (see the module docstring for versions and idempotence); return the
        stored row. `note` is the free text of the `published` row (the Director's rationale).
        `ThesisError` for a thesis that is not ACTIVE, a kill criterion that does not parse (or
        makes no sense for the direction), a bad entry price or an older day."""
        if thesis.status is not ThesisStatus.ACTIVE:
            raise ThesisError(f"only an ACTIVE thesis can be published, got {thesis.status}")
        if not math.isfinite(entry_price) or entry_price <= 0:
            raise ThesisError(f"entry price must be positive and finite, got {entry_price}")
        for text in thesis.kill_criteria:
            check_for_direction(parse_criterion(text), thesis.direction)
        with self._lock:
            rows = self._read(ticker=thesis.ticker)
            same_day = [r for r in rows if r.thesis.as_of == thesis.as_of]
            if same_day:
                return max(same_day, key=lambda r: (r.version, r.seq))
            latest = max(rows, key=lambda r: (r.thesis.as_of, r.version, r.seq), default=None)
            version, kept, entry = 1, thesis, (entry_day, entry_price)
            if latest is not None:
                if thesis.as_of < latest.thesis.as_of:
                    raise ThesisError(
                        f"{thesis.ticker}: a thesis of {thesis.as_of} is older than the stored "
                        f"one of {latest.thesis.as_of}"
                    )
                if latest.status is ThesisStatus.ACTIVE:
                    version = latest.version + 1
                    kept = thesis.model_copy(update={"id": latest.thesis.id})
                    entry = (latest.entry_day, latest.entry_price)
            if version == 1 and self._read(thesis_id=kept.id):
                raise ThesisError(f"thesis id {kept.id} is already used")
            return self._append(
                ThesisRecord(
                    thesis=kept,
                    version=version,
                    seq=0,
                    event="published",
                    day=thesis.as_of,
                    entry_day=entry[0],
                    entry_price=entry[1],
                    review_due=review_due,
                    review_reason=None,
                    note=note,
                    run_id=run_id,
                    created_at=self._clock.now(),
                )
            )

    def _open(self, thesis_id: str) -> ThesisRecord:
        """The latest row of `thesis_id`, which must exist and not be finished."""
        latest = self.get(thesis_id)
        if latest is None:
            raise ThesisError(f"unknown thesis {thesis_id}")
        if latest.status in FINISHED:
            raise ThesisError(
                f"thesis {thesis_id} is {latest.status.value}, a terminal state: it cannot change"
            )
        return latest

    def _next(
        self,
        latest: ThesisRecord,
        *,
        event: str,
        day: date,
        note: str,
        status: ThesisStatus,
        review_due: date | None,
        review_reason: str | None,
    ) -> ThesisRecord:
        return self._append(
            ThesisRecord(
                thesis=latest.thesis.model_copy(update={"status": status}),
                version=latest.version,
                seq=latest.seq + 1,
                event=event,
                day=day,
                entry_day=latest.entry_day,
                entry_price=latest.entry_price,
                review_due=review_due,
                review_reason=review_reason,
                note=note,
                run_id=latest.run_id,
                created_at=self._clock.now(),
            )
        )

    def transition(
        self, thesis_id: str, status: ThesisStatus, *, day: date, reason: str
    ) -> ThesisRecord:
        """Move ACTIVE thesis `thesis_id` to the finished `status` on `day` (`reason` is kept
        as the row's note); return the new row. `ThesisError` for an unknown thesis, a finished
        one, or a target that is not a finished state."""
        with self._lock:
            latest = self._open(thesis_id)
            if status not in FINISHED:
                raise ThesisError(f"a thesis can only move to {[s.value for s in FINISHED]}")
            return self._next(
                latest,
                event=status.value.lower(),
                day=day,
                note=reason,
                status=status,
                review_due=None,
                review_reason=None,
            )

    def close(self, thesis_id: str, reason: str, *, day: date) -> ThesisRecord:
        """Close ACTIVE thesis `thesis_id` (its position is gone) on `day`."""
        return self.transition(thesis_id, ThesisStatus.CLOSED, day=day, reason=reason)

    def set_review(self, thesis_id: str, *, due: date, reason: str, day: date) -> ThesisRecord:
        """Mark ACTIVE thesis `thesis_id` due for review on `due` for `reason`, decided on
        `day`; its status does not change. Return the new row."""
        with self._lock:
            latest = self._open(thesis_id)
            return self._next(
                latest,
                event="review",
                day=day,
                note=reason,
                status=ThesisStatus.ACTIVE,
                review_due=due,
                review_reason=reason,
            )

    # --- predictions ----------------------------------------------------------------------------

    def add_prediction(self, thesis_id: str, version: int, prediction: Prediction) -> bool:
        """Store `prediction`, emitted for `version` of thesis `thesis_id`; `False` when that
        prediction id is already stored. `ThesisError` when the thesis version is unknown."""
        with self._lock:
            if not any(r.version == version for r in self._read(thesis_id=thesis_id)):
                raise ThesisError(f"unknown thesis version {thesis_id} v{version}")
            if any(p.id == prediction.id for _, _, p in self._stored_predictions()):
                return False
            created = self._clock.now()
            if self._database is not None:
                self._database.insert_thesis_predictions(
                    [
                        {
                            "prediction_id": prediction.id,
                            "thesis_id": thesis_id,
                            "version": version,
                            "ticker": prediction.target,
                            "made_at": prediction.made_at,
                            "prediction_json": prediction.model_dump_json(),
                            "created_at": created,
                        }
                    ]
                )
            else:
                self._predictions.append((thesis_id, version, prediction))
            return True

    def _stored_predictions(self) -> list[tuple[str, int, Prediction]]:
        if self._database is None:
            return list(self._predictions)
        frame = self._database.query(
            f"SELECT * FROM {THESIS_PREDICTIONS_TABLE} ORDER BY created_at, prediction_id"
        )
        return [
            (
                str(r["thesis_id"]),
                int(r["version"]),
                Prediction.model_validate_json(r["prediction_json"]),
            )
            for r in _records(frame)
        ]

    def predictions(self, thesis_id: str | None = None) -> tuple[Prediction, ...]:
        """The stored predictions (of `thesis_id` only when given), in the order stored."""
        with self._lock:
            stored = self._stored_predictions()
        return tuple(p for tid, _, p in stored if thesis_id is None or tid == thesis_id)


__all__ = [
    "FINISHED",
    "THESES_COLUMNS",
    "THESIS_PREDICTIONS_COLUMNS",
    "ThesisRecord",
    "ThesisRegistry",
    "thesis_from_row",
    "thesis_row",
]
