"""Stage 36 Task 5: the thesis registry and its lifecycle (plan D3), on the in-memory store and
on the lake database's native tables."""

import threading
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from agent_helpers import StepClock
from thesis_helpers import DAY, T0, make_prediction, make_thesis, prediction_id, thesis_id

from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.errors import ThesisError
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.storage.db import Database
from atlas.core.types import Direction, ThesisStatus


@pytest.fixture(params=["memory", "duckdb"])
def registry(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ThesisRegistry]:
    if request.param == "memory":
        yield ThesisRegistry(clock=StepClock(T0))
        return
    db = Database(Lake(tmp_path / "lake", registry=DEFAULT_REGISTRY.copy()))
    yield ThesisRegistry(db, clock=StepClock(T0))
    db.close()


def publish(registry: ThesisRegistry, **overrides: object) -> object:
    entry = overrides.pop("entry_price", 190.0)
    review = overrides.pop("review_due", date(2024, 6, 20))
    return registry.publish(
        make_thesis(**overrides),
        entry_price=entry,  # type: ignore[arg-type]
        entry_day=DAY,
        review_due=review,  # type: ignore[arg-type]
        run_id="run-1",
    )


def test_a_first_publish_is_version_one(registry: ThesisRegistry) -> None:
    record = publish(registry)
    assert (record.version, record.seq, record.event) == (1, 0, "published")  # type: ignore[attr-defined]
    assert record.thesis == make_thesis()  # type: ignore[attr-defined]
    assert record.status is ThesisStatus.ACTIVE  # type: ignore[attr-defined]
    assert (record.entry_day, record.entry_price) == (DAY, 190.0)  # type: ignore[attr-defined]
    assert record.review_due == date(2024, 6, 20)  # type: ignore[attr-defined]
    assert record.run_id == "run-1"  # type: ignore[attr-defined]
    assert registry.current("AAPL") == record
    assert registry.get(thesis_id(1)) == record
    assert registry.active() == (record,)


def test_nothing_is_current_before_a_publish(registry: ThesisRegistry) -> None:
    assert registry.current("AAPL") is None
    assert registry.get(thesis_id(1)) is None
    assert registry.active() == ()
    assert registry.history(thesis_id(1)) == ()


def test_a_revision_keeps_the_id_and_adds_a_version(registry: ThesisRegistry) -> None:
    first = publish(registry)
    new = make_thesis(id=thesis_id(2), as_of=date(2024, 5, 20), conviction=0.5)
    second = registry.publish(
        new, entry_price=195.0, entry_day=date(2024, 5, 20), review_due=None, run_id="run-2"
    )
    assert second.version == 2  # type: ignore[attr-defined]
    assert second.thesis.id == thesis_id(1)  # the living thesis keeps its id
    assert second.thesis.conviction == 0.5
    assert second.thesis.as_of == date(2024, 5, 20)
    assert registry.current("AAPL") == second
    assert registry.get(thesis_id(1)) == second
    assert [r.version for r in registry.history(thesis_id(1))] == [1, 2]
    assert registry.history(thesis_id(1))[0] == first
    assert registry.get(thesis_id(2)) is None  # the model's id was not kept
    # The position was entered with version 1: a revision keeps its entry day and price, so a
    # drawdown is always measured from the original entry.
    assert (second.entry_day, second.entry_price) == (DAY, 190.0)  # type: ignore[attr-defined]
    assert second.day == date(2024, 5, 20)  # type: ignore[attr-defined]


def test_the_same_day_is_published_once(registry: ThesisRegistry) -> None:
    first = publish(registry)
    again = publish(registry, conviction=0.9)  # a resumed run, a different draft
    assert again == first
    assert len(registry.history(thesis_id(1))) == 1


def test_an_older_day_than_the_stored_one_is_refused(registry: ThesisRegistry) -> None:
    publish(registry)
    with pytest.raises(ThesisError, match="older"):
        registry.publish(
            make_thesis(id=thesis_id(2), as_of=date(2024, 4, 1)),
            entry_price=190.0,
            entry_day=date(2024, 4, 1),
            review_due=None,
            run_id=None,
        )


def test_a_finished_thesis_is_followed_by_a_new_one(registry: ThesisRegistry) -> None:
    publish(registry)
    registry.transition(
        thesis_id(1), ThesisStatus.CLOSED, day=date(2024, 5, 10), reason="position closed"
    )
    new = registry.publish(
        make_thesis(id=thesis_id(2), as_of=date(2024, 6, 3)),
        entry_price=200.0,
        entry_day=date(2024, 6, 3),
        review_due=None,
        run_id=None,
    )
    assert (new.version, new.thesis.id) == (1, thesis_id(2))
    assert registry.current("AAPL") == new
    assert [r.thesis.id for r in registry.active()] == [thesis_id(2)]


@pytest.mark.parametrize(
    "target", [ThesisStatus.INVALIDATED, ThesisStatus.CLOSED, ThesisStatus.EXPIRED]
)
def test_an_active_thesis_can_finish_three_ways(
    registry: ThesisRegistry, target: ThesisStatus
) -> None:
    publish(registry)
    done = registry.transition(thesis_id(1), target, day=date(2024, 6, 1), reason="because")
    assert done.status is target
    assert done.thesis.status is target
    assert done.review_due is None
    assert (done.version, done.seq) == (1, 1)
    assert done.event == target.value.lower()
    assert done.note == "because"
    assert registry.current("AAPL") == done
    assert registry.active() == ()


@pytest.mark.parametrize(
    "first", [ThesisStatus.INVALIDATED, ThesisStatus.CLOSED, ThesisStatus.EXPIRED]
)
@pytest.mark.parametrize(
    "second",
    [ThesisStatus.INVALIDATED, ThesisStatus.CLOSED, ThesisStatus.EXPIRED, ThesisStatus.ACTIVE],
)
def test_a_terminal_state_is_final(
    registry: ThesisRegistry, first: ThesisStatus, second: ThesisStatus
) -> None:
    publish(registry)
    registry.transition(thesis_id(1), first, day=date(2024, 6, 1), reason="x")
    with pytest.raises(ThesisError, match="terminal"):
        registry.transition(thesis_id(1), second, day=date(2024, 6, 2), reason="y")
    assert registry.current("AAPL").status is first  # type: ignore[union-attr]


def test_active_is_not_a_transition_target(registry: ThesisRegistry) -> None:
    publish(registry)
    with pytest.raises(ThesisError):
        registry.transition(thesis_id(1), ThesisStatus.ACTIVE, day=DAY, reason="x")


def test_an_unknown_thesis_cannot_change(registry: ThesisRegistry) -> None:
    with pytest.raises(ThesisError, match="unknown"):
        registry.transition(thesis_id(9), ThesisStatus.CLOSED, day=DAY, reason="x")
    with pytest.raises(ThesisError, match="unknown"):
        registry.set_review(thesis_id(9), due=DAY, reason="x", day=DAY)


def test_close_is_the_explicit_path(registry: ThesisRegistry) -> None:
    publish(registry)
    done = registry.close(thesis_id(1), "position sold", day=date(2024, 6, 1))
    assert done.status is ThesisStatus.CLOSED
    assert done.note == "position sold"


def test_a_review_sets_the_due_date_and_reason(registry: ThesisRegistry) -> None:
    publish(registry)
    reviewed = registry.set_review(
        thesis_id(1), due=date(2024, 5, 15), reason="earnings", day=date(2024, 5, 15)
    )
    assert reviewed.status is ThesisStatus.ACTIVE
    assert (reviewed.review_due, reviewed.review_reason) == (date(2024, 5, 15), "earnings")
    assert reviewed.event == "review"
    assert (reviewed.version, reviewed.seq) == (1, 1)
    assert registry.current("AAPL") == reviewed


def test_a_review_of_a_finished_thesis_is_refused(registry: ThesisRegistry) -> None:
    publish(registry)
    registry.close(thesis_id(1), "done", day=date(2024, 6, 1))
    with pytest.raises(ThesisError, match="terminal"):
        registry.set_review(thesis_id(1), due=date(2024, 6, 2), reason="x", day=date(2024, 6, 2))


def test_rows_are_only_ever_appended(registry: ThesisRegistry) -> None:
    publish(registry)
    registry.set_review(
        thesis_id(1), due=date(2024, 5, 15), reason="earnings", day=date(2024, 5, 15)
    )
    registry.close(thesis_id(1), "done", day=date(2024, 6, 1))
    rows = registry.history(thesis_id(1))
    assert [(r.version, r.seq, r.event) for r in rows] == [
        (1, 0, "published"),
        (1, 1, "review"),
        (1, 2, "closed"),
    ]
    assert [r.status for r in rows] == [
        ThesisStatus.ACTIVE,
        ThesisStatus.ACTIVE,
        ThesisStatus.CLOSED,
    ]
    assert [r.created_at for r in rows] == sorted(r.created_at for r in rows)


def test_a_thesis_that_cannot_be_published_is_refused(registry: ThesisRegistry) -> None:
    with pytest.raises(ThesisError, match="ACTIVE"):
        publish(registry, status=ThesisStatus.CLOSED)
    with pytest.raises(ThesisError, match="kill criterion"):
        publish(registry, kill_criteria=("price_under(3)",))
    with pytest.raises(ThesisError, match="FLAT"):
        publish(registry, direction=Direction.FLAT, kill_criteria=("drawdown_from_entry(0.1)",))
    with pytest.raises(ThesisError, match="entry price"):
        publish(registry, entry_price=0.0)
    with pytest.raises(ThesisError, match="entry price"):
        publish(registry, entry_price=float("nan"))
    assert registry.current("AAPL") is None


def test_theses_of_other_tickers_do_not_mix(registry: ThesisRegistry) -> None:
    publish(registry)
    other = registry.publish(
        make_thesis(id=thesis_id(5), ticker="MSFT"),
        entry_price=400.0,
        entry_day=DAY,
        review_due=None,
        run_id=None,
    )
    assert (other.version, registry.current("MSFT")) == (1, other)
    assert registry.current("AAPL").thesis.id == thesis_id(1)  # type: ignore[union-attr]
    assert {r.thesis.ticker for r in registry.active()} == {"AAPL", "MSFT"}
    assert [r.thesis.ticker for r in registry.active("MSFT")] == ["MSFT"]


def test_predictions_are_stored_once(registry: ThesisRegistry) -> None:
    publish(registry)
    p = make_prediction(1)
    assert registry.add_prediction(thesis_id(1), 1, p) is True
    assert registry.add_prediction(thesis_id(1), 1, p) is False  # idempotent
    assert registry.predictions(thesis_id(1)) == (p,)
    q = make_prediction(2)
    assert registry.add_prediction(thesis_id(1), 1, q) is True
    assert registry.predictions(thesis_id(1)) == (p, q)
    assert registry.predictions() == (p, q)
    assert registry.predictions(thesis_id(7)) == ()
    assert prediction_id(1) != prediction_id(2)


def test_a_prediction_needs_a_stored_thesis_version(registry: ThesisRegistry) -> None:
    publish(registry)
    with pytest.raises(ThesisError, match="unknown thesis version"):
        registry.add_prediction(thesis_id(1), 2, make_prediction(1))
    with pytest.raises(ThesisError, match="unknown thesis version"):
        registry.add_prediction(thesis_id(9), 1, make_prediction(1))
    assert registry.predictions() == ()


def test_parallel_publishes_of_different_tickers(registry: ThesisRegistry) -> None:
    tickers = [f"T{n:02d}" for n in range(12)]
    errors: list[BaseException] = []

    def work(n: int, ticker: str) -> None:
        try:
            registry.publish(
                make_thesis(id=thesis_id(100 + n), ticker=ticker),
                entry_price=10.0,
                entry_day=DAY,
                review_due=None,
                run_id=None,
            )
        except BaseException as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n, t)) for n, t in enumerate(tickers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r.thesis.ticker for r in registry.active()) == sorted(tickers)


def test_parallel_publishes_of_one_day_write_one_version(registry: ThesisRegistry) -> None:
    results: list[object] = []

    def work() -> None:
        results.append(publish(registry))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({id(r) for r in results}) >= 1
    assert len(registry.history(thesis_id(1))) == 1
    assert all(r == results[0] for r in results)


def test_the_database_registry_survives_a_reopen(tmp_path: Path) -> None:
    lake = Lake(tmp_path / "lake", registry=DEFAULT_REGISTRY.copy())
    with Database(lake) as db:
        reg = ThesisRegistry(db, clock=StepClock(T0))
        publish(reg)
        reg.set_review(
            thesis_id(1), due=date(2024, 5, 15), reason="earnings", day=date(2024, 5, 15)
        )
        reg.add_prediction(thesis_id(1), 1, make_prediction(1))
    with Database(lake) as db:
        reg = ThesisRegistry(db, clock=StepClock(T0 + timedelta(days=1)))
        current = reg.current("AAPL")
        assert current is not None
        assert (current.version, current.seq, current.review_reason) == (1, 1, "earnings")
        assert current.thesis == make_thesis()
        assert reg.predictions(thesis_id(1)) == (make_prediction(1),)
        reg.close(thesis_id(1), "done", day=date(2024, 6, 1))
        assert [r.seq for r in reg.history(thesis_id(1))] == [0, 1, 2]


def test_created_at_comes_from_the_clock(registry: ThesisRegistry) -> None:
    first = publish(registry)
    assert first.created_at == T0  # type: ignore[attr-defined]
    assert first.created_at.tzinfo is UTC or first.created_at.utcoffset() == timedelta(0)  # type: ignore[attr-defined]
    assert isinstance(first.created_at, datetime)  # type: ignore[attr-defined]


def test_for_day_finds_the_version_published_that_day(registry: ThesisRegistry) -> None:
    assert registry.for_day("AAPL", DAY) is None
    first = publish(registry)
    found = registry.for_day("AAPL", DAY)
    assert found is not None and found.thesis == first.thesis  # type: ignore[attr-defined]
    assert registry.for_day("AAPL", DAY + timedelta(days=1)) is None
    assert registry.for_day("MSFT", DAY) is None


def test_for_day_gives_the_latest_row_of_that_version(registry: ThesisRegistry) -> None:
    first = publish(registry)
    registry.transition(first.thesis.id, ThesisStatus.INVALIDATED, day=DAY, reason="hit")  # type: ignore[attr-defined]
    found = registry.for_day("AAPL", DAY)
    assert found is not None and found.status is ThesisStatus.INVALIDATED


def test_a_published_row_keeps_the_directors_note(registry: ThesisRegistry) -> None:
    rec = registry.publish(
        make_thesis(),
        entry_price=190.0,
        entry_day=DAY,
        review_due=None,
        run_id=None,
        note="Margins widen [E:rpt:fundamental:summary].",
    )
    assert rec.note == "Margins widen [E:rpt:fundamental:summary]."
    assert registry.current("AAPL").note == rec.note  # type: ignore[union-attr]
    again = registry.publish(
        make_thesis(), entry_price=190.0, entry_day=DAY, review_due=None, run_id=None, note="x"
    )
    assert again.note == rec.note  # the same day writes nothing new


def test_the_newest_thesis_of_a_ticker_wins_whatever_its_id(registry: ThesisRegistry) -> None:
    # Stage 36 audit (mutation survivors): rows are read in thesis-id order, and ids are digests,
    # not times. An old, finished thesis whose id sorts last must not hide the new ACTIVE one.
    later = date(2024, 6, 3)
    registry.publish(
        make_thesis(id=thesis_id(9)), entry_price=190.0, entry_day=DAY, review_due=None, run_id=None
    )
    registry.transition(thesis_id(9), ThesisStatus.INVALIDATED, day=later, reason="hit")
    new = registry.publish(
        make_thesis(id=thesis_id(1), as_of=later),
        entry_price=180.0,
        entry_day=later,
        review_due=None,
        run_id=None,
    )
    assert registry.current("AAPL") == new
    assert registry.active() == (new,)
    assert registry.active("AAPL") == (new,)


def test_close_changes_only_the_named_thesis(registry: ThesisRegistry) -> None:
    publish(registry)
    registry.publish(
        make_thesis(id=thesis_id(2), ticker="MSFT"),
        entry_price=400.0,
        entry_day=DAY,
        review_due=None,
        run_id=None,
    )
    registry.close(thesis_id(2), "position sold", day=date(2024, 6, 1))
    assert registry.get(thesis_id(1)).status is ThesisStatus.ACTIVE  # type: ignore[union-attr]
    assert registry.get(thesis_id(2)).status is ThesisStatus.CLOSED  # type: ignore[union-attr]


def test_rows_read_back_as_plain_python_values(registry: ThesisRegistry) -> None:
    # Stage 36 audit (mutation survivors): DuckDB hands back pandas Timestamps and missing values;
    # a record holds a plain `datetime`, `date`s and `None`, as the in-memory store does.
    registry.publish(make_thesis(), entry_price=190.0, entry_day=DAY, review_due=None, run_id=None)
    (row,) = registry.history(thesis_id(1))
    assert type(row.created_at) is datetime and row.created_at == T0
    assert type(row.day) is date and type(row.entry_day) is date
    assert row.review_due is None and row.review_reason is None and row.run_id is None


def test_a_publish_without_a_note_stores_an_empty_note(registry: ThesisRegistry) -> None:
    # Stage 36 Task 14 (final mutation run): the note defaults to empty, never a placeholder.
    record = registry.publish(
        make_thesis(), entry_price=190.0, entry_day=DAY, review_due=None, run_id=None
    )
    assert record.note == ""
    assert registry.history(thesis_id(1))[0].note == ""


def test_a_positive_entry_price_below_one_is_accepted(registry: ThesisRegistry) -> None:
    # A penny stock is a valid entry: only zero, negative and non-finite prices are refused.
    record = publish(registry, entry_price=0.5)
    assert record.entry_price == 0.5  # type: ignore[attr-defined]


def test_a_same_day_republish_returns_that_day_s_latest_row(registry: ThesisRegistry) -> None:
    # A resumed run of a day whose thesis was already reviewed that day gets the latest row
    # (highest version and change), not the first one.
    publish(registry)
    reviewed = registry.set_review(thesis_id(1), due=DAY, reason="earnings", day=DAY)
    again = publish(registry, conviction=0.9)
    assert again == reviewed
    assert (again.seq, again.event) == (1, "review")  # type: ignore[attr-defined]
    assert len(registry.history(thesis_id(1))) == 2


def test_a_thesis_id_used_by_another_ticker_is_refused_by_name(registry: ThesisRegistry) -> None:
    publish(registry)
    with pytest.raises(ThesisError) as caught:
        publish(registry, ticker="MSFT")
    assert str(caught.value) == f"thesis id {thesis_id(1)} is already used"


def test_a_change_keeps_the_publishing_run_id(registry: ThesisRegistry) -> None:
    # Review and finish rows name the run that published the version they belong to.
    publish(registry)
    reviewed = registry.set_review(thesis_id(1), due=DAY, reason="x", day=DAY)
    done = registry.close(thesis_id(1), "sold", day=date(2024, 6, 1))
    assert reviewed.run_id == done.run_id == "run-1"


def test_a_bad_transition_target_is_refused_with_the_whole_message(
    registry: ThesisRegistry,
) -> None:
    publish(registry)
    with pytest.raises(ThesisError) as caught:
        registry.transition(thesis_id(1), ThesisStatus.ACTIVE, day=DAY, reason="x")
    assert str(caught.value) == "a thesis can only move to ['INVALIDATED', 'CLOSED', 'EXPIRED']"


# --- Stage 37: reading the registry point in time (`as_of`) -----------------------------------


def test_current_as_of_ignores_rows_of_later_days(registry: ThesisRegistry) -> None:
    first = publish(registry)
    review = registry.set_review(
        thesis_id(1), due=date(2024, 5, 10), reason="earnings", day=date(2024, 5, 10)
    )
    revised = registry.publish(
        make_thesis(as_of=date(2024, 5, 20)),
        entry_price=195.0,
        entry_day=date(2024, 5, 20),
        review_due=None,
        run_id="run-2",
    )
    assert registry.current("AAPL", as_of=date(2024, 4, 30)) is None
    assert registry.current("AAPL", as_of=DAY) == first
    assert registry.current("AAPL", as_of=date(2024, 5, 9)) == first
    assert registry.current("AAPL", as_of=date(2024, 5, 10)) == review
    assert registry.current("AAPL", as_of=date(2024, 5, 19)) == review
    assert registry.current("AAPL", as_of=date(2024, 5, 20)) == revised
    assert registry.current("AAPL") == revised


def test_current_as_of_ignores_a_later_invalidation(registry: ThesisRegistry) -> None:
    first = publish(registry)
    gone = registry.transition(
        thesis_id(1), ThesisStatus.INVALIDATED, day=date(2024, 5, 15), reason="price_below(150)"
    )
    assert registry.current("AAPL", as_of=date(2024, 5, 14)) == first
    assert registry.current("AAPL", as_of=date(2024, 5, 15)) == gone
    assert registry.active(as_of=date(2024, 5, 14)) == (first,)
    assert registry.active(as_of=date(2024, 5, 15)) == ()
    assert registry.active() == ()


def test_active_as_of_ignores_theses_published_later(registry: ThesisRegistry) -> None:
    aapl = publish(registry)
    msft = registry.publish(
        make_thesis(id=thesis_id(2), ticker="MSFT", as_of=date(2024, 5, 8)),
        entry_price=400.0,
        entry_day=date(2024, 5, 8),
        review_due=None,
        run_id="run-2",
    )
    assert registry.active(as_of=date(2024, 5, 7)) == (aapl,)
    assert registry.active(as_of=date(2024, 5, 8)) == (aapl, msft)
    assert registry.active("MSFT", as_of=date(2024, 5, 7)) == ()
    assert registry.active("MSFT", as_of=date(2024, 5, 8)) == (msft,)
    assert registry.active() == (aapl, msft)
