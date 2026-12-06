"""The test suite's own hygiene (`tests/conftest.py`): a process-wide `Database` opened on a
test's `tmp_path` lake is closed when that test ends.

`get_database` keeps one open DuckDB connection per database file for the process (by design:
production uses one lake). Each open DuckDB database holds about 50 native threads, and a
replayed research team opens seven lakes in temporary folders, so a serial `uv run pytest -q`
used to keep thousands of threads alive and hit the per-process limit ("can't start new
thread", Stage 36 part 8). The two tests run in file order (one file per xdist worker)."""

from pathlib import Path

from atlas.core.storage import Lake
from atlas.core.storage.db import Database, get_database

_OPENED: list[Database] = []


def test_a_test_opens_a_database_on_its_tmp_path(tmp_path: Path) -> None:
    database = get_database(Lake(tmp_path / "lake"))
    _OPENED.append(database)
    assert not database.closed


def test_that_database_was_closed_when_its_test_ended() -> None:
    assert len(_OPENED) == 1
    assert _OPENED[0].closed
