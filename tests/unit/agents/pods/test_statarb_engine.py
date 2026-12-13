"""Stage 39 Task 6: the Stat-Arb pod's pair book engine (plan R6, R7, R9, D5).

The engine must reproduce the Stage 23 `pairs_backtest` exactly (the equivalence test runs
both on the Stage 23 planted-pairs world, the same returns panel) and add the two pod rules:
a leg that left the universe or has no data closes the pair and locks it."""

import dataclasses
import math
from collections.abc import Collection
from datetime import date

import numpy as np
import pandas as pd
import pytest
from statarb_world import Universe, planted_universe

from atlas.agents.pods.statarb import (
    Advance,
    LivePair,
    PairBook,
    PairEventKind,
    advance,
    book_fingerprint,
    replay,
)
from atlas.core.config import StatArbConfig
from atlas.core.errors import ConfigError, LookAheadError
from atlas.core.pit import tag_label
from atlas.quant.statarb.backtest import PairsBacktestResult, pairs_backtest
from atlas.quant.statarb.selection import coint_pvalue, log_price_panel
from atlas.quant.statarb.signals import (
    Event,
    PairState,
    SpreadState,
    latest_zscore,
    target_weights,
    zscore_lookback,
)

CFG = StatArbConfig()
PERIODS = 252
FIRST = 530  # the window's first session (row of the returns panel)


@pytest.fixture(scope="module")
def world() -> Universe:
    return planted_universe(91, n=820, noise_names=1)


@pytest.fixture(scope="module")
def lp(world: Universe) -> pd.DataFrame:
    return log_price_panel(world.returns)


def _days(world: Universe, first: int = FIRST, last: int | None = None) -> list[date]:
    index = world.returns.index
    stop = len(index) if last is None else last + 1
    return [d.date() for d in index[first:stop]]


def _all(world: Universe) -> Collection[str]:
    return list(world.returns.columns)


@pytest.fixture(scope="module")
def run(world: Universe, lp: pd.DataFrame) -> tuple[Advance, ...]:
    days = _days(world)
    return replay(
        PairBook.empty(book_fingerprint(CFG)),
        days,
        lp,
        members_on=lambda _day: _all(world),
        sectors=world.sectors,
        config=CFG,
        periods=PERIODS,
    )


@pytest.fixture(scope="module")
def reference(world: Universe) -> PairsBacktestResult:
    days = _days(world)
    return pairs_backtest(world.returns, world.sectors, start=days[0], end=days[-1], config=CFG)


def _one(
    book: PairBook,
    day: date,
    lp: pd.DataFrame,
    world: Universe,
    members: Collection[str] | None = None,
    config: StatArbConfig = CFG,
) -> Advance:
    return advance(
        book,
        day,
        lp,
        members=_all(world) if members is None else members,
        sectors=world.sectors,
        config=config,
        periods=PERIODS,
    )


# --- equivalence with Stage 23 (R7) ---------------------------------------------------------------


def test_the_engine_reproduces_pairs_backtest_session_by_session(
    run: tuple[Advance, ...], reference: PairsBacktestResult
) -> None:
    targets = reference.backtest.weights
    assert len(run) == len(targets) == len(reference.daily)
    opened = nets = 0
    for adv, (ts, row), (_, daily) in zip(
        run, targets.iterrows(), reference.daily.iterrows(), strict=True
    ):
        assert adv.day == ts.date()
        assert len(adv.book.pairs) == daily["selected"]
        assert len(adv.signals) == daily["open_pairs"]
        mine = target_weights(adv.signals, pair_gross=CFG.pair_gross)
        # A name long in one pair and short in another nets to exactly 0 on both sides.
        nets += int((mine == 0).sum())
        assert mine[mine != 0].to_dict() == row[row != 0].to_dict()  # exact, float for float
        opened += len(adv.signals)
    assert opened > 50  # the run trades


def test_the_engine_events_are_the_backtest_trades(
    run: tuple[Advance, ...], reference: PairsBacktestResult
) -> None:
    entries = sorted(
        (adv.day, e.pair_id, e.kind.value)
        for adv in run
        for e in adv.events
        if e.kind in (PairEventKind.ENTER_LONG, PairEventKind.ENTER_SHORT)
    )
    trades = reference.trades
    expected_entries = sorted(
        (row.entry, row.pair_id, "enter_long" if row.side == "long_spread" else "enter_short")
        for row in trades.itertuples()
    )
    assert entries == expected_entries
    exits = sorted(
        (adv.day, e.pair_id, e.kind.value)
        for adv in run
        for e in adv.events
        if e.kind not in (PairEventKind.ENTER_LONG, PairEventKind.ENTER_SHORT) and e.closed
    )
    closed = trades[trades["exit"].notna()]
    assert exits == sorted((row.exit, row.pair_id, row.exit_event) for row in closed.itertuples())
    assert len(closed) >= 10


def test_formation_runs_on_the_first_session_and_each_new_month(
    run: tuple[Advance, ...], reference: PairsBacktestResult
) -> None:
    formed = [adv.day for adv in run if adv.formed]
    days = [adv.day for adv in run]
    expected = [d for i, d in enumerate(days) if i == 0 or d.month != days[i - 1].month]
    assert formed == expected
    frame = reference.selections
    selected = sorted(set(zip(frame["formed"], frame["pair_id"], strict=True)))
    mine = sorted({(adv.day, pid) for adv in run if adv.formed for pid in adv.selected})
    assert mine == selected
    for adv in run:
        assert adv.book.formed == max(d for d in formed if d <= adv.day)
        assert adv.book.day == adv.day


def test_formation_needs_formation_sessions_of_history(world: Universe, lp: pd.DataFrame) -> None:
    empty = PairBook.empty(book_fingerprint(CFG))
    # formation - 1 rows before the session: a formation with no pair; formation rows: pairs.
    short = _one(empty, world.returns.index[CFG.formation - 1].date(), lp, world)
    assert short.formed and short.selected == () and short.book.pairs == {}
    enough = _one(empty, world.returns.index[CFG.formation].date(), lp, world)
    assert enough.formed and enough.selected


def test_breakdown_pvalue_is_retested_every_breakdown_every_sessions(
    run: tuple[Advance, ...], lp: pd.DataFrame
) -> None:
    # Over the first month after the first formation: the p-value in use changes only on the
    # sessions where (sessions since formation) % breakdown_every == 0, and then equals the
    # order-free test on the formation values ending the session before.
    first_month = [adv for adv in run if adv.book.formed == run[0].day]
    assert len(first_month) > 2 * CFG.breakdown_every
    pid = sorted(run[0].book.pairs)[0]
    index = list(lp.index)
    for adv in first_month:
        live = adv.book.pairs.get(pid)
        if live is None:
            continue
        assert adv.book.since_formation == first_month.index(adv)
        if adv.book.since_formation % CFG.breakdown_every == 0:
            k = index.index(pd.Timestamp(adv.day))
            window = lp.iloc[k - CFG.formation : k]
            expected = coint_pvalue(window[live.params.y], window[live.params.x])
            assert live.pvalue == pytest.approx(expected, rel=1e-12)
        else:
            prev = first_month[first_month.index(adv) - 1].book.pairs[pid]
            assert live.pvalue == prev.pvalue or (
                math.isnan(live.pvalue) and math.isnan(prev.pvalue)
            )


def test_z_uses_the_closes_before_the_session(run: tuple[Advance, ...], lp: pd.DataFrame) -> None:
    index = list(lp.index)
    checked = 0
    for adv in run[:60]:
        for sig in adv.signals:
            live = adv.book.pairs[sig.pair_id]
            p = live.params
            k = index.index(pd.Timestamp(adv.day))
            n = zscore_lookback(p.half_life, CFG)
            spread = (lp[p.y] - p.hedge_ratio * lp[p.x]).to_numpy()[max(k - n, 0) : k]
            z, _ = latest_zscore(spread, n)
            if live.params_next is None:
                assert sig.z == pytest.approx(z, rel=1e-12)
                checked += 1
    assert checked > 10


# --- state rules ----------------------------------------------------------------------------------


def _formed_book(run: tuple[Advance, ...]) -> PairBook:
    return run[0].book


def _next_month_first(world: Universe, after: date) -> tuple[int, date]:
    for i, ts in enumerate(world.returns.index):
        d = ts.date()
        if d > after and d.month != after.month:
            return i, d
    raise AssertionError("no later month")


def test_an_open_pair_not_reselected_closes_as_deselected(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    pid = sorted(book.pairs)[0]
    live = book.pairs[pid]
    ghost = dataclasses.replace(live.params, pair_id="AAA~ZZZ", y="AAA", x="ZZZ")
    open_ghost = LivePair(params=ghost, state=PairState(SpreadState.LONG, 3), pvalue=0.01)
    flat_ghost = LivePair(
        params=dataclasses.replace(ghost, pair_id="AAB~ZZZ", y="AAB"), state=PairState()
    )
    pairs = {**book.pairs, "AAA~ZZZ": open_ghost, "AAB~ZZZ": flat_ghost}
    start = dataclasses.replace(book, pairs=pairs)
    k, day = _next_month_first(world, book.day)
    stepped = replay(
        start,
        _days(world, FIRST + 1, k),
        lp,
        members_on=lambda _d: _all(world),
        sectors=world.sectors,
        config=CFG,
        periods=PERIODS,
    )
    # Before the formation the ghost legs are not members: the open one closes.
    first = stepped[0]
    kinds = {(e.pair_id, e.kind, e.closed) for e in first.events}
    assert ("AAA~ZZZ", PairEventKind.LEFT_UNIVERSE, True) in kinds
    assert not any(e.pair_id == "AAB~ZZZ" for e in first.events)
    assert first.book.pairs["AAB~ZZZ"].state == PairState(locked=True)
    assert first.book.pairs["AAA~ZZZ"].state == PairState(locked=True)
    # At the formation both ghosts are dropped; the closed one with no new event.
    last = stepped[-1]
    assert last.formed and last.day == day
    assert "AAA~ZZZ" not in last.book.pairs and "AAB~ZZZ" not in last.book.pairs


def test_deselection_closes_an_open_pair_at_the_formation(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    pid = sorted(book.pairs)[0]
    live = book.pairs[pid]
    k, day = _next_month_first(world, book.day)
    # The day before the formation, the pair is open; at the formation no member is left,
    # so nothing is selected and the open pair closes as deselected.
    prev = dataclasses.replace(
        book,
        day=world.returns.index[k - 1].date(),
        since_formation=k - 1 - FIRST,
        pairs={pid: dataclasses.replace(live, state=PairState(SpreadState.SHORT, 2))},
    )
    adv = _one(prev, day, lp, world, members=[])
    assert adv.formed and adv.selected == ()
    assert [(e.pair_id, e.kind, e.closed) for e in adv.events] == [
        (pid, PairEventKind.DESELECTED, True)
    ]
    assert adv.book.pairs == {} and adv.signals == ()


def test_a_reselected_open_pair_keeps_its_parameters_until_flat(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    k, day = _next_month_first(world, book.day)
    prev_day = world.returns.index[k - 1].date()
    fresh = _one(dataclasses.replace(book, day=prev_day, pairs={}), day, lp, world)
    pid = next(p for p in sorted(fresh.selected) if p in book.pairs)
    live = book.pairs[pid]
    old = dataclasses.replace(live.params, hedge_ratio=live.params.hedge_ratio * 1.01)
    # Open long, far from the time stop, with a z that keeps it open: params stay, the new
    # ones wait in params_next.
    held = LivePair(params=old, state=PairState(SpreadState.LONG, 1), pvalue=0.01)
    prev = dataclasses.replace(book, day=prev_day, pairs={pid: held})
    adv = _one(prev, day, lp, world)
    after = adv.book.pairs[pid]
    if after.state.state is SpreadState.FLAT:
        # It exited on the formation session itself: the new parameters apply at once.
        assert after.params == fresh.book.pairs[pid].params and after.params_next is None
    else:
        assert after.params == old
        assert after.params_next == fresh.book.pairs[pid].params
    # Forced flat by the time stop: the swap happens in the same session.
    nearly = dataclasses.replace(
        held, state=PairState(SpreadState.LONG, math.ceil(CFG.time_stop_mult * old.half_life))
    )
    adv2 = _one(dataclasses.replace(prev, pairs={pid: nearly}), day, lp, world)
    swapped = adv2.book.pairs[pid]
    assert swapped.state.state is SpreadState.FLAT
    assert swapped.params == fresh.book.pairs[pid].params and swapped.params_next is None


def test_a_reselected_flat_or_locked_pair_starts_fresh(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    k, day = _next_month_first(world, book.day)
    prev_day = world.returns.index[k - 1].date()
    fresh = _one(dataclasses.replace(book, day=prev_day, pairs={}), day, lp, world)
    pid = next(p for p in sorted(fresh.selected) if p in book.pairs)
    locked = dataclasses.replace(book.pairs[pid], state=PairState(locked=True))
    adv = _one(dataclasses.replace(book, day=prev_day, pairs={pid: locked}), day, lp, world)
    assert adv.book.pairs[pid].params == fresh.book.pairs[pid].params
    assert adv.book.pairs[pid].state == fresh.book.pairs[pid].state


def test_a_leg_leaving_the_universe_closes_and_locks_the_pair(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    assert not run[1].formed  # the next session is no formation
    book = _formed_book(run)
    pid = sorted(book.pairs)[0]
    live = book.pairs[pid]
    day = world.returns.index[FIRST + 1].date()
    opened = dataclasses.replace(
        book, pairs={pid: dataclasses.replace(live, state=PairState(SpreadState.LONG, 1))}
    )
    members = [s for s in _all(world) if s != live.params.x]
    adv = _one(opened, day, lp, world, members=members)
    assert [(e.pair_id, e.kind, e.closed) for e in adv.events] == [
        (pid, PairEventKind.LEFT_UNIVERSE, True)
    ]
    assert adv.book.pairs[pid].state == PairState(locked=True)
    assert all(s.pair_id != pid for s in adv.signals)
    # A flat pair with such a leg is locked silently.
    flat = dataclasses.replace(book, pairs={pid: dataclasses.replace(live, state=PairState())})
    adv2 = _one(flat, day, lp, world, members=members)
    assert adv2.events == () and adv2.book.pairs[pid].state == PairState(locked=True)


def test_a_leg_without_data_closes_and_locks_the_pair(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    pid = sorted(book.pairs)[0]
    live = book.pairs[pid]
    day = world.returns.index[FIRST + 1].date()
    opened = dataclasses.replace(
        book, pairs={pid: dataclasses.replace(live, state=PairState(SpreadState.SHORT, 1))}
    )
    # A NaN close in the z window (e.g. a missing bar) and a missing column.
    gap = lp.copy()
    gap.iloc[FIRST - 1, gap.columns.get_loc(live.params.y)] = np.nan
    for panel in (gap, lp.drop(columns=[live.params.y])):
        adv = _one(opened, day, panel, world)
        assert [(e.pair_id, e.kind, e.closed) for e in adv.events] == [
            (pid, PairEventKind.NO_DATA, True)
        ]
        assert adv.book.pairs[pid].state == PairState(locked=True)
        assert adv.signals == ()


def test_advance_uses_only_rows_dated_before_the_day(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = _formed_book(run)
    day = world.returns.index[FIRST + 1].date()
    truncated = lp.loc[lp.index < pd.Timestamp(day)]
    a = _one(book, day, lp, world)
    b = _one(book, day, truncated, world)
    assert a.book == b.book and a.signals == b.signals and a.events == b.events
    assert a.book == run[1].book and a.signals == run[1].signals


# --- guards and serialisation ---------------------------------------------------------------------


def test_a_session_on_or_before_the_books_day_is_refused(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    book = run[3].book
    with pytest.raises(ValueError, match="after"):
        _one(book, book.day, lp, world)
    with pytest.raises(ValueError, match="after"):
        _one(book, run[0].day, lp, world)


def test_a_book_from_other_settings_is_refused(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    other = CFG.model_copy(update={"entry_z": 2.5})
    assert book_fingerprint(other) != book_fingerprint(CFG)
    with pytest.raises(ConfigError, match="other settings"):
        _one(run[0].book, world.returns.index[FIRST + 1].date(), lp, world, config=other)


def test_labels_are_refused(run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame) -> None:
    with pytest.raises(LookAheadError):
        _one(run[0].book, world.returns.index[FIRST + 1].date(), tag_label(lp), world)


def test_the_book_serialises_and_round_trips(run: tuple[Advance, ...]) -> None:
    import json

    for adv in (run[0], run[len(run) // 2], run[-1]):
        data = adv.book.to_dict()
        text = json.dumps(data, allow_nan=False)
        back = PairBook.from_dict(json.loads(text))
        assert back == adv.book
        assert back.to_dict() == data
    empty = PairBook.empty(book_fingerprint(CFG))
    assert PairBook.from_dict(empty.to_dict()) == empty
    assert empty.day is None and empty.formed is None and empty.pairs == {}


def test_the_book_is_read_only(run: tuple[Advance, ...]) -> None:
    book = run[0].book
    with pytest.raises(dataclasses.FrozenInstanceError):
        book.day = date(2020, 1, 1)  # type: ignore[misc]
    with pytest.raises(TypeError):
        book.pairs["x"] = None  # type: ignore[index]


def test_live_pair_rejects_bad_values(run: tuple[Advance, ...]) -> None:
    live = next(iter(run[0].book.pairs.values()))
    with pytest.raises(ValueError, match="params_next"):
        dataclasses.replace(live, params_next=dataclasses.replace(live.params, pair_id="A~B"))
    with pytest.raises(ValueError, match="pvalue"):
        dataclasses.replace(live, pvalue=1.5)


def test_events_name_closes(run: tuple[Advance, ...]) -> None:
    kinds = {e.kind for adv in run for e in adv.events}
    assert {PairEventKind.ENTER_LONG, PairEventKind.ENTER_SHORT} <= kinds
    assert {k.value for k in PairEventKind} >= {e.value for e in Event}
    for adv in run:
        for e in adv.events:
            if e.kind in (PairEventKind.ENTER_LONG, PairEventKind.ENTER_SHORT):
                assert not e.closed and e.z is not None
            elif e.kind is PairEventKind.DESELECTED:
                assert e.closed and e.z is None


# --- from the audit (Task 10) ---------------------------------------------------------------------


def test_live_pair_and_book_reject_inconsistent_state(run: tuple[Advance, ...]) -> None:
    book = run[0].book
    live = next(iter(book.pairs.values()))
    assert live.state.state is SpreadState.FLAT
    with pytest.raises(ValueError, match="waits only on an open pair"):
        dataclasses.replace(live, params_next=live.params)
    with pytest.raises(ValueError, match="since_formation"):
        dataclasses.replace(book, since_formation=-1)
    other = sorted(book.pairs)[1]
    with pytest.raises(ValueError, match="filed under"):
        dataclasses.replace(book, pairs={other: live})


def test_books_compare_and_hash_by_content(run: tuple[Advance, ...]) -> None:
    book = run[0].book
    copy = PairBook.from_dict(book.to_dict())
    assert copy == book and hash(copy) == hash(book)
    assert len({book, copy, run[1].book}) == 2
    assert book != book.to_dict() and (book == "book") is False


def test_log_prices_must_be_unique_and_ascending(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    day = world.returns.index[FIRST + 1].date()
    for bad in (lp.iloc[::-1], pd.concat([lp.iloc[:10], lp.iloc[9:]])):
        with pytest.raises(ValueError, match="unique, ascending"):
            _one(run[0].book, day, bad, world)


def _retest_step(run: tuple[Advance, ...]) -> tuple[int, str]:
    """A step of the first month whose session re-tests the p-value, and a pair whose re-test
    changes it (so keeping the old value is visible)."""
    for i in range(1, len(run)):
        adv, prev = run[i], run[i - 1]
        if adv.book.formed != run[0].day or adv.book.since_formation == 0:
            continue
        if adv.book.since_formation % CFG.breakdown_every:
            continue
        for pid, live in adv.book.pairs.items():
            before = prev.book.pairs[pid].pvalue
            if math.isfinite(before) and live.pvalue != before:
                return i, pid
    raise AssertionError("no re-test that changes a p-value")


def test_a_retest_that_cannot_run_keeps_the_last_finite_pvalue(
    run: tuple[Advance, ...], world: Universe, lp: pd.DataFrame
) -> None:
    # Fail safe (module docstring, step 3): a NaN test never replaces a finite p-value. Two
    # ways a re-test cannot run while the z window is complete: a gap early in the formation
    # window, and fewer than `formation` rows before the session.
    i, pid = _retest_step(run)
    prev, day = run[i - 1].book, run[i].day
    live = prev.pairs[pid]
    k = list(lp.index).index(pd.Timestamp(day))
    gap = lp.copy()
    gap.iloc[k - CFG.formation, gap.columns.get_loc(live.params.y)] = np.nan
    short = lp.iloc[k - 2 * zscore_lookback(live.params.half_life, CFG) :]
    for panel in (gap, short):
        adv = _one(prev, day, panel, world)
        assert adv.book.pairs[pid].pvalue == live.pvalue
        assert all(e.kind is not PairEventKind.NO_DATA for e in adv.events)
    # With the full panel the same session re-tests to another value.
    assert _one(prev, day, lp, world).book.pairs[pid].pvalue == run[i].book.pairs[pid].pvalue
    assert run[i].book.pairs[pid].pvalue != live.pvalue
