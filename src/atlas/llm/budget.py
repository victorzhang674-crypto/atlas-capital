"""Hard LLM budgets (spec A8): a per-call output token cap, a daily cap and a per-run cap.

An attempt is refused before it reaches the provider when its upper-bound cost would cross a
cap (Codex A12: the bound is provider-specific and covers the whole request).
Callers treat `BudgetExceeded` like any `LLMError`: fail safe, no new research.
"""

import fcntl
import os
import threading
import weakref
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import BinaryIO

from atlas.core.config import LLMBudgets, ModelPrice
from atlas.core.errors import BudgetExceeded, LLMError
from atlas.llm.cost import TOKENS_PER_PRICE_UNIT, CostLedger, max_rates


class _ReservationBook:
    """In-flight USD reservations shared by every guard on one ledger."""

    def __init__(self, lock_path: Path | None = None) -> None:
        self.lock_path = lock_path
        self.lease: BinaryIO | None = None
        self.active = 0
        self.lock = threading.Lock()
        self.pending_day: defaultdict[date, float] = defaultdict(float)
        self.pending_run: defaultdict[str | None, float] = defaultdict(float)

    @contextmanager
    def process_lease(self) -> Iterator[None]:
        """Keep the ledger exclusive to this process through reserve, send and record."""
        if self.lock_path is None:
            yield
            return
        with self.lock:
            if self.active == 0:
                try:
                    lease = self.lock_path.open("ab")
                    try:
                        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError:
                        lease.close()
                        raise
                except BlockingIOError as exc:
                    raise LLMError(
                        "another process has LLM calls in flight on this ledger"
                    ) from exc
                except OSError as exc:
                    raise LLMError("cannot lock the database LLM budget") from exc
                self.lease = lease
            self.active += 1
        try:
            yield
        finally:
            with self.lock:
                self.active -= 1
                if self.active == 0 and self.lease is not None:
                    self.lease.close()
                    self.lease = None


_BOOKS_LOCK = threading.Lock()
_MEMORY_BOOKS: weakref.WeakKeyDictionary[CostLedger, _ReservationBook] = weakref.WeakKeyDictionary()
_DATABASE_BOOKS: dict[Path, _ReservationBook] = {}


def _after_fork() -> None:
    global _BOOKS_LOCK, _MEMORY_BOOKS
    for book in _DATABASE_BOOKS.values():
        if book.lease is not None:
            # Close the inherited duplicate without unlocking the parent's lease.
            book.lease.close()
    _DATABASE_BOOKS.clear()
    _MEMORY_BOOKS = weakref.WeakKeyDictionary()
    _BOOKS_LOCK = threading.Lock()


os.register_at_fork(after_in_child=_after_fork)


def _reservation_book(ledger: CostLedger) -> _ReservationBook:
    """The reservation book for `ledger`: one per database file, or one per in-memory ledger."""
    database = ledger.database
    with _BOOKS_LOCK:
        if database is None:
            book = _MEMORY_BOOKS.get(ledger)
            if book is None:
                book = _ReservationBook()
                _MEMORY_BOOKS[ledger] = book
            return book
        key = database.path.resolve()
        book = _DATABASE_BOOKS.get(key)
        if book is None:
            book = _ReservationBook(key.with_suffix(".llm-budget.lock"))
            _DATABASE_BOOKS[key] = book
        return book


class BudgetGuard:
    """Enforces `budgets` against the spend in `ledger` plus the calls still in flight.

    `reserve` holds an attempt's upper-bound cost (USD, `bound_usd`) until the attempt has
    been recorded, so parallel calls cannot jointly overshoot a cap. A cap is crossed only if
    a vendor bills more than the bound (logged as `llm.reservation_overrun`). Guards that share a
    database, or one in-memory ledger, share those in-flight holds. A database admits one
    process at a time, with parallel calls within that process.
    """

    def __init__(self, budgets: LLMBudgets, ledger: CostLedger) -> None:
        self._budgets = budgets
        self._ledger = ledger

    def check_max_tokens(self, max_tokens: int) -> None:
        """Raise `BudgetExceeded` if `max_tokens` is above `per_agent_call_max_tokens`."""
        cap = self._budgets.per_agent_call_max_tokens
        if max_tokens > cap:
            raise BudgetExceeded(
                f"max_tokens {max_tokens} exceeds llm.budgets.per_agent_call_max_tokens ({cap})",
                scope="per_agent_call_max_tokens",
                limit=cap,
                spent=max_tokens,
            )

    def bound_usd(self, prompt_tokens: int, max_tokens: int, price: ModelPrice) -> float:
        """The most one provider attempt can cost in USD: `prompt_tokens` (the provider's
        upper bound on the prompt it sends) at the highest prompt rate and `max_tokens`
        output tokens at the highest output rate, over the base rates and every window of
        `price` (Codex A12). Independent of the hour: the bill's instant is only known after
        the call."""
        rates = max_rates(price)
        return (prompt_tokens * rates.prompt + max_tokens * rates.output) / TOKENS_PER_PRICE_UNIT

    @contextmanager
    def reserve(self, estimate_usd: float, *, day: date, run_id: str | None) -> Iterator[None]:
        """Hold `estimate_usd` (an attempt's `bound_usd`) against the budgets of UTC day `day`
        and run `run_id` for the duration of the block.

        Raises `BudgetExceeded` (scope `daily_usd` or `per_run_usd`) without holding anything
        when spend + reservations in flight + this amount would exceed a cap. Record the
        attempt's cost in the ledger before leaving the block.
        """
        book = _reservation_book(self._ledger)
        with book.process_lease():
            with book.lock:
                day_spent, run_spent = self._ledger.spent_on(day), self._ledger.spent_in_run(run_id)
                day_cap, run_cap = self._budgets.daily_usd, self._budgets.per_run_usd
                self._check("daily_usd", day_cap, day_spent, book.pending_day[day], estimate_usd)
                self._check(
                    "per_run_usd", run_cap, run_spent, book.pending_run[run_id], estimate_usd
                )
                book.pending_day[day] += estimate_usd
                book.pending_run[run_id] += estimate_usd
            try:
                yield
            finally:
                with book.lock:
                    self._release(book.pending_day, day, estimate_usd)
                    self._release(book.pending_run, run_id, estimate_usd)

    @staticmethod
    def _check(scope: str, limit: float, spent: float, pending: float, estimate: float) -> None:
        if spent + pending + estimate > limit:
            raise BudgetExceeded(
                f"LLM budget llm.budgets.{scope} ({limit:.4f} USD) would be exceeded: "
                f"{spent:.4f} USD spent, {pending:.4f} USD in flight, "
                f"this call may cost up to {estimate:.4f} USD",
                scope=scope,
                limit=limit,
                spent=spent,
            )

    @staticmethod
    def _release[K](pending: defaultdict[K, float], key: K, amount: float) -> None:
        pending[key] -= amount
        if pending[key] <= 1e-12:
            del pending[key]
