"""DuckDB over the lake: session-only views of the curated tables and read-only queries.

The database file is `<lake root>/atlas.duckdb`. It stores only native tables (the
append-only `audit_events` mirror, `llm_usage` (one row per billed LLM response), `llm_cache`,
`agent_runs` (one row per agent run, Stage 26), the agent memory tables `episodes` and
`lessons` (Stage 27), `debates` (one row per debate transcript, Stage 35) and the thesis
registry's `theses` (one row per version and change) and `thesis_predictions` (Stage 36)). Curated
Parquet tables are exposed as views registered on this connection alone, never stored in the
file, so moving the lake or opening the file read-only (the dashboard) never meets stale
paths. The connection runs with `TimeZone = 'UTC'` and can touch no file outside the lake
root: `enable_external_access = false` with the lake as the only allowed directory, and the
configuration locked, so a query cannot read `read_csv('/any/path')` or turn the setting back
on.

No SQL is built by formatting values into text: values are bound as `?` / `$name`
parameters, and views are created through the relation API.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Self

import duckdb
import pandas as pd

from atlas.core.audit import AuditEvent, AuditLog, canonical_json
from atlas.core.errors import DataError
from atlas.core.logging import get_logger
from atlas.core.storage.lake import DATA_FILE, Lake

DB_FILENAME = "atlas.duckdb"
AUDIT_TABLE = "audit_events"

_AUDIT_DDL = """
CREATE TABLE IF NOT EXISTS audit_events (
    event_id   VARCHAR PRIMARY KEY,
    run_id     VARCHAR NOT NULL,
    seq        INTEGER NOT NULL,
    ts         TIMESTAMPTZ NOT NULL,
    as_of      DATE,
    actor      VARCHAR NOT NULL,
    event_type VARCHAR NOT NULL,
    payload    JSON NOT NULL,
    prev_hash  VARCHAR NOT NULL,
    hash       VARCHAR NOT NULL,
    UNIQUE (run_id, seq)
)
"""

_INSERT_AUDIT = "INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
_STORED_AUDIT = "SELECT event_id, hash FROM audit_events WHERE run_id = ? ORDER BY seq"

LLM_USAGE_TABLE = "llm_usage"

LLM_USAGE_COLUMNS = (
    "call_id",
    "ts",
    "day",
    "run_id",
    "agent",
    "step",
    "tier",
    "provider",
    "model",
    "input_tokens",
    "cached_input_tokens",
    "cache_write_tokens",
    "output_tokens",
    "reasoning_tokens",
    "cost_usd",
    "latency_ms",
    "cache_hit",
    "attempt",
    "status",
)
"""Columns of `llm_usage`, in table order (see `Database.insert_llm_usage`)."""

_LLM_USAGE_DDL = """
CREATE TABLE IF NOT EXISTS llm_usage (
    call_id             VARCHAR PRIMARY KEY,
    ts                  TIMESTAMPTZ NOT NULL,
    day                 DATE NOT NULL,
    run_id              VARCHAR,
    agent               VARCHAR,
    step                VARCHAR,
    tier                VARCHAR NOT NULL,
    provider            VARCHAR NOT NULL,
    model               VARCHAR NOT NULL,
    input_tokens        BIGINT NOT NULL,
    cached_input_tokens BIGINT NOT NULL,
    cache_write_tokens  BIGINT NOT NULL,
    output_tokens       BIGINT NOT NULL,
    reasoning_tokens    BIGINT NOT NULL,
    cost_usd            DOUBLE NOT NULL,
    latency_ms          DOUBLE NOT NULL,
    cache_hit           BOOLEAN NOT NULL,
    attempt             INTEGER NOT NULL,
    status              VARCHAR NOT NULL
)
"""

_INSERT_LLM_USAGE = (
    f"INSERT INTO llm_usage ({', '.join(LLM_USAGE_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in LLM_USAGE_COLUMNS)})"
)

LLM_CACHE_TABLE = "llm_cache"

LLM_CACHE_COLUMNS = (
    "key",
    "created_at",
    "provider",
    "model",
    "request_json",
    "response_json",
    "usage",
)
"""Columns of `llm_cache`, in table order (see `Database.put_llm_cache`)."""

_LLM_CACHE_DDL = """
CREATE TABLE IF NOT EXISTS llm_cache (
    key           VARCHAR PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL,
    provider      VARCHAR NOT NULL,
    model         VARCHAR NOT NULL,
    request_json  VARCHAR NOT NULL,
    response_json VARCHAR NOT NULL,
    usage         VARCHAR NOT NULL
)
"""

_PUT_LLM_CACHE = (
    "INSERT OR {action} INTO llm_cache "
    f"({', '.join(LLM_CACHE_COLUMNS)}) VALUES ({', '.join('?' for _ in LLM_CACHE_COLUMNS)})"
)

AGENT_RUNS_TABLE = "agent_runs"

AGENT_RUNS_COLUMNS = (
    "agent_run_id",
    "run_id",
    "agent",
    "tier",
    "as_of",
    "cutoff",
    "started_at",
    "finished_at",
    "status",
    "prompt_name",
    "prompt_version",
    "prompt_digest",
    "versions",
    "inputs_digest",
    "tool_calls",
    "evidence_ids",
    "cited_ids",
    "unknown_ids",
    "uncited_claims",
    "output_json",
    "usage",
    "cost_usd",
    "llm_calls",
    "cache_hits",
    "error",
)
"""Columns of `agent_runs`, in table order (see `Database.insert_agent_runs`)."""

_AGENT_RUNS_DDL = """
CREATE TABLE IF NOT EXISTS agent_runs (
    agent_run_id   VARCHAR PRIMARY KEY,
    run_id         VARCHAR,
    agent          VARCHAR NOT NULL,
    tier           VARCHAR NOT NULL,
    as_of          DATE NOT NULL,
    cutoff         TIMESTAMPTZ NOT NULL,
    started_at     TIMESTAMPTZ NOT NULL,
    finished_at    TIMESTAMPTZ NOT NULL,
    status         VARCHAR NOT NULL,
    prompt_name    VARCHAR NOT NULL,
    prompt_version INTEGER NOT NULL,
    prompt_digest  VARCHAR NOT NULL,
    versions       VARCHAR NOT NULL,
    inputs_digest  VARCHAR NOT NULL,
    tool_calls     VARCHAR NOT NULL,
    evidence_ids   VARCHAR NOT NULL,
    cited_ids      VARCHAR NOT NULL,
    unknown_ids    VARCHAR NOT NULL,
    uncited_claims VARCHAR NOT NULL,
    output_json    VARCHAR,
    usage          VARCHAR NOT NULL,
    cost_usd       DOUBLE NOT NULL,
    llm_calls      INTEGER NOT NULL,
    cache_hits     INTEGER NOT NULL,
    error          VARCHAR
)
"""

_INSERT_AGENT_RUNS = (
    f"INSERT INTO agent_runs ({', '.join(AGENT_RUNS_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in AGENT_RUNS_COLUMNS)})"
)

DEBATES_TABLE = "debates"

DEBATES_COLUMNS = (
    "debate_id",
    "run_id",
    "ticker",
    "as_of",
    "balance",
    "bull_points",
    "bear_points",
    "red_team_target",
    "early_stop_round",
    "turns",
    "transcript_json",
    "created_at",
)
"""Columns of `debates`, in table order (see `Database.insert_debates`)."""

_DEBATES_DDL = """
CREATE TABLE IF NOT EXISTS debates (
    debate_id        VARCHAR PRIMARY KEY,
    run_id           VARCHAR,
    ticker           VARCHAR NOT NULL,
    as_of            DATE NOT NULL,
    balance          DOUBLE NOT NULL,
    bull_points      INTEGER NOT NULL,
    bear_points      INTEGER NOT NULL,
    red_team_target  VARCHAR,
    early_stop_round INTEGER,
    turns            INTEGER NOT NULL,
    transcript_json  VARCHAR NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL
)
"""

_INSERT_DEBATES = (
    f"INSERT INTO debates ({', '.join(DEBATES_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in DEBATES_COLUMNS)})"
)

THESES_TABLE = "theses"

THESES_COLUMNS = (
    "thesis_id",
    "version",
    "seq",
    "ticker",
    "as_of",
    "status",
    "event",
    "event_day",
    "entry_day",
    "entry_price",
    "review_due",
    "review_reason",
    "note",
    "thesis_json",
    "run_id",
    "created_at",
)
"""Columns of `theses` (the thesis registry, Stage 36), in table order (see
`Database.insert_theses`): one row per thesis version and per change of it."""

_THESES_DDL = """
CREATE TABLE IF NOT EXISTS theses (
    thesis_id     VARCHAR NOT NULL,
    version       INTEGER NOT NULL,
    seq           INTEGER NOT NULL,
    ticker        VARCHAR NOT NULL,
    as_of         DATE NOT NULL,
    status        VARCHAR NOT NULL,
    event         VARCHAR NOT NULL,
    event_day     DATE NOT NULL,
    entry_day     DATE NOT NULL,
    entry_price   DOUBLE NOT NULL,
    review_due    DATE,
    review_reason VARCHAR,
    note          VARCHAR NOT NULL,
    thesis_json   VARCHAR NOT NULL,
    run_id        VARCHAR,
    created_at    TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (thesis_id, version, seq)
)
"""

_INSERT_THESES = (
    f"INSERT INTO theses ({', '.join(THESES_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in THESES_COLUMNS)})"
)

THESIS_PREDICTIONS_TABLE = "thesis_predictions"

THESIS_PREDICTIONS_COLUMNS = (
    "prediction_id",
    "thesis_id",
    "version",
    "ticker",
    "made_at",
    "prediction_json",
    "created_at",
)
"""Columns of `thesis_predictions` (Stage 36), in table order: the `Prediction` each thesis
version emitted, for Stage 53's scoring."""

_THESIS_PREDICTIONS_DDL = """
CREATE TABLE IF NOT EXISTS thesis_predictions (
    prediction_id   VARCHAR PRIMARY KEY,
    thesis_id       VARCHAR NOT NULL,
    version         INTEGER NOT NULL,
    ticker          VARCHAR NOT NULL,
    made_at         TIMESTAMPTZ NOT NULL,
    prediction_json VARCHAR NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL
)
"""

_INSERT_THESIS_PREDICTIONS = (
    f"INSERT INTO thesis_predictions ({', '.join(THESIS_PREDICTIONS_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in THESIS_PREDICTIONS_COLUMNS)})"
)

EPISODES_TABLE = "episodes"

EPISODES_COLUMNS = (
    "id",
    "agent",
    "symbol",
    "created_at",
    "situation_text",
    "decision_json",
    "outcome_json",
    "settled_at",
    "run_id",
)
"""Columns of `episodes` (agent memory, Stage 27), in table order."""

_EPISODES_DDL = """
CREATE TABLE IF NOT EXISTS episodes (
    id             VARCHAR PRIMARY KEY,
    agent          VARCHAR NOT NULL,
    symbol         VARCHAR,
    created_at     TIMESTAMPTZ NOT NULL,
    situation_text VARCHAR NOT NULL,
    decision_json  VARCHAR NOT NULL,
    outcome_json   VARCHAR,
    settled_at     TIMESTAMPTZ,
    run_id         VARCHAR
)
"""

_INSERT_EPISODES = (
    f"INSERT INTO episodes ({', '.join(EPISODES_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in EPISODES_COLUMNS)})"
)

LESSONS_TABLE = "lessons"

LESSONS_COLUMNS = (
    "id",
    "agent",
    "created_at",
    "text",
    "tags",
    "source_episode_ids",
    "quality_score",
    "superseded_by",
    "superseded_at",
)
"""Columns of `lessons` (agent memory, Stage 27), in table order."""

_LESSONS_DDL = """
CREATE TABLE IF NOT EXISTS lessons (
    id                 VARCHAR PRIMARY KEY,
    agent              VARCHAR NOT NULL,
    created_at         TIMESTAMPTZ NOT NULL,
    text               VARCHAR NOT NULL,
    tags               VARCHAR NOT NULL,
    source_episode_ids VARCHAR NOT NULL,
    quality_score      DOUBLE,
    superseded_by      VARCHAR,
    superseded_at      TIMESTAMPTZ
)
"""

_INSERT_LESSONS = (
    f"INSERT INTO lessons ({', '.join(LESSONS_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in LESSONS_COLUMNS)})"
)

_Params = Sequence[object] | Mapping[str, object] | None

_log = get_logger(__name__)


class Database:
    """One DuckDB connection to `<lake root>/atlas.duckdb`, with a view per registered table.

    Views are rebuilt before a query whenever `lake.generation` has moved (writes through the
    same `Lake` object) or a table was registered; call `refresh()` after writes made
    elsewhere. Thread-safe (one lock around the connection). Use `get_database(lake)` for the
    process-wide instance.
    """

    def __init__(self, lake: Lake, *, read_only: bool = False) -> None:
        """Open (creating if needed, unless `read_only`) the lake's database file and create
        `audit_events`, `llm_usage`, `llm_cache`, `agent_runs`, `episodes`, `lessons`,
        `debates`, `theses` and `thesis_predictions` if missing. `read_only` needs an existing
        file."""
        self._lake = lake
        self._path = lake.root / DB_FILENAME
        self._read_only = read_only
        self._lock = threading.RLock()
        self._views_state: tuple[int, tuple[str, ...]] | None = None
        self._con: duckdb.DuckDBPyConnection | None = duckdb.connect(
            str(self._path), read_only=read_only
        )
        try:
            self._con.execute("SET TimeZone = 'UTC'")
            if not read_only:
                self._con.execute(_AUDIT_DDL)
                self._con.execute(_LLM_USAGE_DDL)
                self._con.execute(_LLM_CACHE_DDL)
                self._con.execute(_AGENT_RUNS_DDL)
                self._con.execute(_EPISODES_DDL)
                self._con.execute(_LESSONS_DDL)
                self._con.execute(_DEBATES_DDL)
                self._con.execute(_THESES_DDL)
                self._con.execute(_THESIS_PREDICTIONS_DDL)
            self._confine_to_lake()
            self.refresh()
        except BaseException:
            self.close()
            raise

    @property
    def path(self) -> Path:
        """The DuckDB database file."""
        return self._path

    @property
    def lake(self) -> Lake:
        """The lake whose tables this database exposes."""
        return self._lake

    @property
    def read_only(self) -> bool:
        """`True` if the file was opened read-only."""
        return self._read_only

    @property
    def closed(self) -> bool:
        """`True` after `close()`."""
        return self._con is None

    def _confine_to_lake(self) -> None:
        """Allow file access only under the lake root (as given and resolved), then lock the
        configuration so no later statement can widen it."""
        con = self._connection()
        roots = sorted({f"{self._lake.root}/", f"{self._lake.root.resolve()}/"})
        con.execute("SET allowed_directories = ?", [roots])
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")

    def _connection(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            raise ValueError(f"database {self._path} is closed")
        return self._con

    def _current_state(self) -> tuple[int, tuple[str, ...]]:
        return (self._lake.generation, self._lake.registry.names())

    def refresh(self) -> None:
        """Re-register one view per table in the lake's registry: over the table's Parquet
        glob if it has files, else over an empty table with the schema's column types."""
        with self._lock:
            con = self._connection()
            for name in self._lake.registry.names():
                schema = self._lake.table_schema(name)
                if self._lake.table_files(name):
                    glob = str(self._lake.table_path(name) / "**" / DATA_FILE)
                    con.register(name, con.read_parquet(glob, hive_partitioning=False))
                else:
                    con.register(name, schema.arrow_schema().empty_table())
            self._views_state = self._current_state()

    def query(self, sql: str, params: _Params = None) -> pd.DataFrame:
        """Run one `SELECT` statement with bound `params` (`?` placeholders take a sequence,
        `$name` placeholders a mapping) and return the rows as pandas.

        Dates come back as `datetime.date`, timestamps with time zone as `datetime64[us, UTC]`.
        Anything other than exactly one `SELECT` (writes, DDL, `COPY`, `ATTACH`, `SET`, several
        statements) raises `ValueError`; DuckDB errors from running the query propagate.
        """
        try:
            statements = duckdb.extract_statements(sql)
        except duckdb.Error as exc:
            raise ValueError(f"cannot parse SQL: {exc}") from exc
        if len(statements) != 1:
            raise ValueError(f"query takes exactly one statement, got {len(statements)}")
        if statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError(f"query only runs SELECT statements, got {statements[0].type.name}")
        with self._lock:
            con = self._connection()
            if self._views_state != self._current_state():
                self.refresh()
            relation = con.sql(sql, params=params)
            assert relation is not None  # a SELECT always yields a relation
            frame: pd.DataFrame = relation.to_arrow_table().to_pandas()
        return frame

    def mirror_audit_log(self, path: Path) -> int:
        """Copy the events of one run's audit log (`runs/<run_id>/audit.jsonl`) that are not
        yet in `audit_events`; return how many rows were inserted.

        The JSONL file is the source of truth and must pass `AuditLog.verify_chain` and hold
        one run. Rows already mirrored for that run must be an exact prefix of the file (same
        `event_id` and `hash`, in order), so a log rewritten after mirroring raises `DataError`
        instead of being copied. Re-mirroring is idempotent; inserts run in one transaction.
        `seq` is the event's 0-based line number. Raises `DataError` for a missing, broken or
        diverging log and `ValueError` on a read-only database.
        """
        if self._read_only:
            raise ValueError(f"cannot mirror an audit log into read-only database {self._path}")
        if not path.is_file():
            raise DataError(f"audit log {path} is missing")
        data = path.read_bytes()
        if not AuditLog.verify_chain(path) or not path.read_bytes().startswith(data):
            raise DataError(f"audit log {path} fails hash chain verification; not mirrored")
        lines = data.decode("utf-8").split("\n")[:-1]  # complete lines only
        events = [AuditEvent.model_validate_json(line) for line in lines]
        if not events:
            return 0
        run_ids = {event.run_id for event in events}
        if len(run_ids) != 1:
            raise DataError(f"audit log {path} holds {len(run_ids)} runs; the mirror needs one")
        run_id = events[0].run_id
        with self._lock:
            con = self._connection()
            con.execute("BEGIN TRANSACTION")
            try:
                stored = con.execute(_STORED_AUDIT, [run_id]).fetchall()
                known = [(e.event_id, e.hash) for e in events[: len(stored)]]
                if len(stored) > len(events) or [tuple(row) for row in stored] != known:
                    raise DataError(
                        f"audit log {path} diverges from the {len(stored)} event(s) already "
                        f"mirrored for run {run_id}"
                    )
                rows = [
                    (
                        e.event_id,
                        e.run_id,
                        seq,
                        e.ts,
                        e.as_of,
                        e.actor,
                        e.event_type.value,
                        canonical_json(e.payload),
                        e.prev_hash,
                        e.hash,
                    )
                    for seq, e in enumerate(events[len(stored) :], start=len(stored))
                ]
                if rows:
                    con.executemany(_INSERT_AUDIT, rows)
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
        _log.info("audit.mirror", mirrored_run_id=run_id, inserted=len(rows), total=len(events))
        return len(rows)

    def insert_llm_usage(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `llm_usage` (one per billed LLM response) and return how many.

        Each row maps exactly `LLM_USAGE_COLUMNS` to values: `call_id` (unique), `ts`
        (tz-aware UTC instant the response was costed), `day` (its UTC date), `run_id`,
        `agent`, `step` (nullable labels), `tier`, `provider`, `model`, the token counts
        (whole tokens; `reasoning_tokens` are part of `output_tokens`), `cost_usd` (USD),
        `latency_ms` (milliseconds), `cache_hit`, `attempt` (1, or 2 for a repair retry) and
        `status`. The batch is one transaction: a duplicate `call_id` or a null in a required
        column raises `DataError` and stores nothing. Raises `ValueError` for a row with
        missing or unknown columns and on a read-only database.
        """
        return self._append("llm_usage", LLM_USAGE_COLUMNS, _INSERT_LLM_USAGE, rows)

    def insert_agent_runs(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `agent_runs` (one per agent run, Stage 26) and return how many.

        Each row maps exactly `AGENT_RUNS_COLUMNS` to values (see `atlas.agents.trace`:
        `trace_row`). The batch is one transaction: a duplicate `agent_run_id` or a null in a
        required column raises `DataError` and stores nothing. Raises `ValueError` for a row
        with missing or unknown columns and on a read-only database.
        """
        return self._append("agent_runs", AGENT_RUNS_COLUMNS, _INSERT_AGENT_RUNS, rows)

    def insert_debates(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `debates` (one per debate transcript, Stage 35) and return how many.

        Each row maps exactly `DEBATES_COLUMNS` to values (see `atlas.agents.debate.store`:
        `debate_id` is the record's ULID, `transcript_json` the whole `DebateTranscript`). The
        batch is one transaction; a repeated `debate_id` or a null in a required column raises
        `DataError` and stores nothing."""
        return self._append(DEBATES_TABLE, DEBATES_COLUMNS, _INSERT_DEBATES, rows)

    def insert_theses(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `theses` (the thesis registry, Stage 36) and return how many.

        Each row maps exactly `THESES_COLUMNS` to values (see `atlas.agents.thesis.registry`:
        `thesis_json` is the whole `InvestmentThesis` as of the row). The batch is one
        transaction; a repeated (`thesis_id`, `version`, `seq`) or a null in a required column
        raises `DataError` and stores nothing."""
        return self._append(THESES_TABLE, THESES_COLUMNS, _INSERT_THESES, rows)

    def insert_thesis_predictions(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `thesis_predictions` (Stage 36) and return how many.

        Each row maps exactly `THESIS_PREDICTIONS_COLUMNS` to values; `prediction_json` is the
        whole `Prediction`. One transaction; a repeated `prediction_id` or a null in a
        required column raises `DataError` and stores nothing."""
        return self._append(
            THESIS_PREDICTIONS_TABLE,
            THESIS_PREDICTIONS_COLUMNS,
            _INSERT_THESIS_PREDICTIONS,
            rows,
        )

    def insert_episodes(self, rows: Sequence[Mapping[str, object]]) -> int:
        """Append rows to `episodes` (agent memory, Stage 27) and return how many.

        Each row maps exactly `EPISODES_COLUMNS` to values (see `atlas.agents.memory.store`).
        The batch is one transaction: a duplicate `id` or a null in a required column raises
        `DataError` and stores nothing. Raises `ValueError` for a row with missing or unknown
        columns and on a read-only database.
        """
        return self._append("episodes", EPISODES_COLUMNS, _INSERT_EPISODES, rows)

    def settle_episode(self, episode_id: str, outcome_json: str, settled_at: datetime) -> None:
        """Set the outcome of episode `episode_id`, known from the tz-aware `settled_at`.

        An episode settles once: `DataError` if it is unknown or already settled (the stored
        outcome is never rewritten). `ValueError` on a read-only database.
        """
        self._writable("episodes")
        with self._lock:
            con = self._connection()
            con.execute("BEGIN TRANSACTION")
            try:
                found = con.execute(
                    "SELECT settled_at FROM episodes WHERE id = ?", [episode_id]
                ).fetchall()
                if not found:
                    raise DataError(f"no episode {episode_id!r} to settle")
                if found[0][0] is not None:
                    raise DataError(f"episode {episode_id!r} is already settled")
                con.execute(
                    "UPDATE episodes SET outcome_json = ?, settled_at = ? WHERE id = ?",
                    [outcome_json, settled_at, episode_id],
                )
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def insert_lesson(self, row: Mapping[str, object], *, supersedes: str | None = None) -> None:
        """Insert one `lessons` row (agent memory, Stage 27); if `supersedes` names a stored
        lesson, mark it superseded by the new one at the new one's `created_at`, in the same
        transaction.

        The row maps exactly `LESSONS_COLUMNS` to values. `DataError` (and nothing stored) for
        a duplicate `id`, a null in a required column, or a `supersedes` lesson that is unknown
        or already superseded. `ValueError` for missing or unknown columns and on a read-only
        database.
        """
        self._writable("lessons")
        self._check_columns("lessons", LESSONS_COLUMNS, [row])
        with self._lock:
            con = self._connection()
            con.execute("BEGIN TRANSACTION")
            try:
                if supersedes is not None:
                    found = con.execute(
                        "SELECT superseded_by FROM lessons WHERE id = ?", [supersedes]
                    ).fetchall()
                    if not found:
                        raise DataError(f"no lesson {supersedes!r} to supersede")
                    if found[0][0] is not None:
                        raise DataError(f"lesson {supersedes!r} is already superseded")
                try:
                    con.execute(_INSERT_LESSONS, [row[column] for column in LESSONS_COLUMNS])
                except duckdb.ConstraintException as exc:
                    raise DataError(f"lessons rejected the row for {row['id']}: {exc}") from exc
                if supersedes is not None:
                    con.execute(
                        "UPDATE lessons SET superseded_by = ?, superseded_at = ? WHERE id = ?",
                        [row["id"], row["created_at"], supersedes],
                    )
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise

    def _writable(self, table: str) -> None:
        if self._read_only:
            raise ValueError(f"cannot write to {table} of read-only database {self._path}")

    @staticmethod
    def _check_columns(
        table: str, columns: tuple[str, ...], rows: Sequence[Mapping[str, object]]
    ) -> None:
        expected = set(columns)
        for row in rows:
            if set(row) != expected:
                odd = sorted(expected.symmetric_difference(row))
                raise ValueError(f"{table} row has missing or unknown columns: {odd}")

    def _append(
        self,
        table: str,
        columns: tuple[str, ...],
        statement: str,
        rows: Sequence[Mapping[str, object]],
    ) -> int:
        """Append `rows` (each mapping exactly `columns`) to `table` in one transaction."""
        if self._read_only:
            raise ValueError(f"cannot insert into {table} of read-only database {self._path}")
        self._check_columns(table, columns, rows)
        values = [[row[column] for column in columns] for row in rows]
        if not values:
            return 0
        with self._lock:
            con = self._connection()
            con.execute("BEGIN TRANSACTION")
            try:
                con.executemany(statement, values)
                con.execute("COMMIT")
            except duckdb.ConstraintException as exc:
                con.execute("ROLLBACK")
                raise DataError(f"{table} rejected {len(values)} row(s): {exc}") from exc
            except BaseException:
                con.execute("ROLLBACK")
                raise
        return len(values)

    def put_llm_cache(self, rows: Sequence[Mapping[str, object]], *, replace: bool) -> int:
        """Store rows in `llm_cache` (one per recorded LLM answer) and return how many were
        written.

        Each row maps exactly `LLM_CACHE_COLUMNS` to values: `key` (the request's SHA-256),
        `created_at` (tz-aware UTC instant), `provider`, `model`, `request_json`,
        `response_json` and `usage` (JSON text). A row whose `key` is already stored replaces
        the old one when `replace`, else is skipped (the first writer wins). The batch is one
        transaction; a null in a column raises `DataError` and stores nothing. Raises
        `ValueError` for a row with missing or unknown columns and on a read-only database.
        """
        if self._read_only:
            raise ValueError(f"cannot write the LLM cache of read-only database {self._path}")
        expected = set(LLM_CACHE_COLUMNS)
        for row in rows:
            if set(row) != expected:
                odd = sorted(expected.symmetric_difference(row))
                raise ValueError(f"llm_cache row has missing or unknown columns: {odd}")
        values = [[row[column] for column in LLM_CACHE_COLUMNS] for row in rows]
        if not values:
            return 0
        statement = _PUT_LLM_CACHE.format(action="REPLACE" if replace else "IGNORE")
        with self._lock:
            con = self._connection()
            before = _count(con, LLM_CACHE_TABLE)
            con.execute("BEGIN TRANSACTION")
            try:
                con.executemany(statement, values)
                con.execute("COMMIT")
            except duckdb.ConstraintException as exc:
                con.execute("ROLLBACK")
                raise DataError(f"llm_cache rejected {len(values)} row(s): {exc}") from exc
            except BaseException:
                con.execute("ROLLBACK")
                raise
            after = _count(con, LLM_CACHE_TABLE)
        return len(values) if replace else after - before

    def swap_llm_cache(
        self,
        row: Mapping[str, object],
        *,
        matches: Callable[[dict[str, object] | None], bool],
    ) -> bool:
        """Store `row` in `llm_cache` only if `matches(current)` holds for the row stored under
        its key now (`None` when there is none), in one transaction; return whether it was
        stored. This is a compare-and-set: a writer that lost a race finds the winner's row,
        `matches` says no, and nothing is overwritten. `row` maps exactly
        `LLM_CACHE_COLUMNS`; `ValueError` on a read-only database or bad columns."""
        if self._read_only:
            raise ValueError(f"cannot write the LLM cache of read-only database {self._path}")
        if set(row) != set(LLM_CACHE_COLUMNS):
            odd = sorted(set(LLM_CACHE_COLUMNS).symmetric_difference(row))
            raise ValueError(f"llm_cache row has missing or unknown columns: {odd}")
        with self._lock:
            con = self._connection()
            con.execute("BEGIN TRANSACTION")
            try:
                found = con.execute("SELECT * FROM llm_cache WHERE key = ?", [row["key"]])
                names = [d[0] for d in found.description or ()]
                rows = found.fetchall()
                current = dict(zip(names, rows[0], strict=True)) if rows else None
                if not matches(current):
                    con.execute("ROLLBACK")
                    return False
                con.execute("DELETE FROM llm_cache WHERE key = ?", [row["key"]])
                con.execute(
                    _PUT_LLM_CACHE.format(action="IGNORE"),
                    [row[column] for column in LLM_CACHE_COLUMNS],
                )
                con.execute("COMMIT")
            except duckdb.ConstraintException as exc:
                con.execute("ROLLBACK")
                raise DataError(f"llm_cache rejected the row for {row['key']}: {exc}") from exc
            except BaseException:
                con.execute("ROLLBACK")
                raise
        return True

    def delete_llm_cache(self, key: str) -> bool:
        """Delete the `llm_cache` row of `key`; return whether there was one."""
        if self._read_only:
            raise ValueError(f"cannot write the LLM cache of read-only database {self._path}")
        with self._lock:
            con = self._connection()
            before = _count(con, LLM_CACHE_TABLE)
            con.execute("DELETE FROM llm_cache WHERE key = ?", [key])
            return _count(con, LLM_CACHE_TABLE) < before

    def prune_llm_cache(self, before: datetime) -> int:
        """Delete the `llm_cache` rows created strictly before the tz-aware instant `before`
        and return how many were deleted."""
        if before.tzinfo is None or before.utcoffset() is None:
            raise ValueError(f"naive datetime {before!r}; pass a timezone-aware datetime")
        if self._read_only:
            raise ValueError(f"cannot prune the LLM cache of read-only database {self._path}")
        with self._lock:
            con = self._connection()
            n_before = _count(con, LLM_CACHE_TABLE)
            con.execute("DELETE FROM llm_cache WHERE created_at < ?", [before])
            return n_before - _count(con, LLM_CACHE_TABLE)

    def close(self) -> None:
        """Close the connection (idempotent) and forget it as the process-wide instance."""
        with self._lock:
            if self._con is not None:
                self._con.close()
                self._con = None
        with _OPEN_LOCK:
            key = _key(self._lake)
            if _OPEN.get(key) is self:
                del _OPEN[key]

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()


def _count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    rows = con.execute(f"SELECT count(*) FROM {table}").fetchall()
    return int(rows[0][0])


_OPEN: dict[Path, Database] = {}
_OPEN_LOCK = threading.Lock()


def _key(lake: Lake) -> Path:
    return (lake.root / DB_FILENAME).resolve()


def get_database(lake: Lake) -> Database:
    """The process-wide read-write `Database` for `lake`'s database file, opened on first use.

    Lakes with the same root share one instance (bound to the first `Lake` object passed); a
    closed instance is replaced by a new one.
    """
    with _OPEN_LOCK:
        key = _key(lake)
        database = _OPEN.get(key)
        if database is None or database.closed:
            database = Database(lake)
            _OPEN[key] = database
        return database


def close_databases(under: Path) -> int:
    """Close every process-wide `Database` (`get_database`) whose file is inside the folder
    `under`, and return how many were closed. Call it before removing a folder of temporary
    lakes: each open DuckDB database holds its connection and its worker threads (about 50)
    until the process ends."""
    root = under.resolve()
    with _OPEN_LOCK:
        inside = [database for key, database in _OPEN.items() if key.is_relative_to(root)]
    for database in inside:
        database.close()
    return len(inside)
