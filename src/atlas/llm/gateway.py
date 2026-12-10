"""`LLMGateway`: the one door every agent uses to call a model (spec §3, §11; Stage 24)."""

import math
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC

from pydantic import BaseModel, ValidationError
from ulid import ULID

from atlas.core.clock import Clock, LiveClock
from atlas.core.config import AtlasConfig, ModelPrice
from atlas.core.errors import (
    BudgetExceeded,
    CacheMiss,
    ConfigError,
    LLMError,
    LLMTransientError,
)
from atlas.core.logging import get_logger
from atlas.core.run_context import current_run_context
from atlas.core.storage import Lake, get_database
from atlas.core.types.base import FrozenDict
from atlas.llm.budget import BudgetGuard
from atlas.llm.cache import CacheEntry, CacheMode, LLMCache, StoredResult, cache_key, request_json
from atlas.llm.cost import CostLedger, UsageRecord, UsageStatus, cost_usd
from atlas.llm.hygiene import with_data_policy
from atlas.llm.providers.offline import OfflineProvider
from atlas.llm.schemas import (
    LLMProvider,
    LLMResult,
    Message,
    ProviderRequest,
    ProviderResponse,
    Tier,
    ToolSpec,
    Usage,
)

MAX_TEMPERATURE = 2.0
"""Largest sampling temperature a call may ask for."""

REPAIR_RETRIES = 1
"""Repair retries after an answer that fails schema validation (stage protocol §4: once)."""

MAX_ERROR_CHARS = 2000
"""A validation error is cut to this many characters in the repair message and in errors."""

_log = get_logger(__name__)

_FENCE_RE = re.compile(r"^\s*```[A-Za-z]*[ \t]*\n?(.*?)\s*```\s*$", re.DOTALL)


def _parse(schema: type[BaseModel], content: str) -> BaseModel:
    """`content` validated as JSON of `schema`; one surrounding markdown code fence is
    ignored. Raises pydantic's `ValidationError` for bad JSON or a schema mismatch."""
    fenced = _FENCE_RE.match(content)
    return schema.model_validate_json(fenced.group(1) if fenced else content.strip())


def _error_text(exc: ValidationError) -> str:
    """The validation errors as short text: no input echo, no documentation URLs."""
    lines = [
        f"{'.'.join(str(part) for part in error['loc']) or '<root>'}: {error['msg']}"
        for error in exc.errors(include_url=False, include_input=False)
    ]
    return "\n".join(lines)[:MAX_ERROR_CHARS]


def _repair_messages(
    schema: type[BaseModel], response: ProviderResponse, error: str
) -> tuple[Message, ...]:
    """The turns added for a repair retry: the rejected answer (if it had any text) and a
    user message that shows the validation error."""
    ask = Message.user(
        f"Your previous answer is not valid JSON for the required schema {schema.__name__}.\n"
        f"Validation error:\n{error}\n"
        "Answer again with one corrected JSON object and nothing else."
    )
    if not response.content.strip():
        return (ask,)
    return (Message.assistant(response.content), ask)


class _OutageGuard:
    """Counts transient failures in a row across a gateway's calls and marks the vendor down
    for a cool-down once there are `failures` of them (`llm.retry.outage_*`). Thread-safe."""

    def __init__(self, failures: int, cooldown: float, monotonic: Callable[[], float]) -> None:
        self._failures = failures
        self._cooldown = cooldown
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._streak = 0
        self._down_until: float | None = None

    def check(self, provider: str, model: str) -> None:
        """Raise `LLMError` while the vendor is marked down."""
        with self._lock:
            if self._down_until is None:
                return
            left = self._down_until - self._monotonic()
            if left <= 0:  # cool-down over: let this call try (the streak stays, so one
                self._down_until = None  # more failure marks the vendor down again)
                return
            streak = self._streak
        raise LLMError(
            f"{provider} is marked down after {streak} transient failures in a row; calls to "
            f"{model} fail at once for {left:.0f} s more (llm.retry.outage_cooldown_seconds)"
        )

    def answered(self) -> None:
        """The vendor answered: the streak is over."""
        with self._lock:
            self._streak = 0
            self._down_until = None

    def failed(self, exc: LLMTransientError, provider: str) -> bool:
        """Count `exc` (unless it is a rate limit with a `Retry-After`); return whether the
        vendor is now marked down."""
        if self._failures == 0:
            return False
        with self._lock:
            if exc.retry_after is None:
                self._streak += 1
                if self._streak >= self._failures and self._down_until is None:
                    self._down_until = self._monotonic() + self._cooldown
                    _log.error(
                        "llm.vendor_down",
                        provider=provider,
                        failures=self._streak,
                        cooldown_seconds=self._cooldown,
                    )
            return self._down_until is not None


class LLMGateway:
    """Provider-agnostic access to tiered models.

    For every call the gateway picks the tier's model, adds the data-policy system text,
    refuses the call if a budget would be exceeded, retries transient failures, validates
    structured output (one repair retry), costs each provider response and writes it to
    `ledger` (default: a new in-memory `CostLedger`).

    With a `cache` the gateway replays recorded answers and records new ones as `cache_mode`
    says (default: `config.llm.cache.mode`; a gateway built with no `cache` never caches).
    A hit costs nothing: no budget is checked, no provider is called, the result has
    `cache_hit = True` and the ledger gets a `cache_hit` row with cost 0.

    While the vendor is marked down (`llm.retry.outage_failures` transient failures in a
    row) every call that needs the provider fails at once with `LLMError` for
    `llm.retry.outage_cooldown_seconds`; cache hits are still served.

    `clock` is the wall clock used for billing time (default `LiveClock()`; prices and the
    daily budget follow real UTC time, not simulated time), `sleep` waits between retries,
    `timer` measures latency in seconds and `monotonic` times the outage cool-down.
    """

    def __init__(
        self,
        provider: LLMProvider,
        config: AtlasConfig,
        *,
        ledger: CostLedger | None = None,
        clock: Clock | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timer: Callable[[], float] = time.perf_counter,
        cache: LLMCache | None = None,
        cache_mode: CacheMode | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        mode: CacheMode = cache_mode or (config.llm.cache.mode if cache is not None else "off")
        if mode != "off" and cache is None:
            raise ConfigError(f"cache mode {mode!r} needs a cache: pass `cache=LLMCache(...)`")
        self._cache = cache
        self._cache_mode: CacheMode = mode
        self._key_locks_guard = threading.Lock()
        self._key_locks: dict[str, tuple[threading.Lock, int]] = {}
        self._recorded: set[str] = set()
        self._provider = provider
        self._llm = config.llm
        self._ledger = ledger if ledger is not None else CostLedger()
        self._budget = BudgetGuard(config.llm.budgets, self._ledger)
        self._clock: Clock = clock or LiveClock()
        self._sleep = sleep
        self._timer = timer
        retry = config.llm.retry
        self._outage = _OutageGuard(retry.outage_failures, retry.outage_cooldown_seconds, monotonic)

    @property
    def provider(self) -> LLMProvider:
        """The provider behind this gateway."""
        return self._provider

    @property
    def cache(self) -> LLMCache | None:
        """The record/replay cache behind this gateway, if any."""
        return self._cache

    @property
    def cache_mode(self) -> CacheMode:
        """How the cache is used: `off` when there is none or it is switched off."""
        return self._cache_mode

    @property
    def ledger(self) -> CostLedger:
        """The usage ledger this gateway writes to."""
        return self._ledger

    def complete(
        self,
        messages: Sequence[Message],
        *,
        tier: Tier = "quick",
        schema: type[BaseModel] | None = None,
        tools: Sequence[ToolSpec] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> LLMResult:
        """Call the `tier` model with `messages` and return its costed answer.

        `temperature` is in [0, 2] and is a hint (providers that reject sampling parameters
        drop it). `max_tokens` caps the output tokens of one provider response (default: the
        tier's `llm.max_output_tokens`; upper limit: `per_agent_call_max_tokens`). `metadata`
        labels the call; `agent` and `step` key `FakeLLM` scripts and the usage ledger.

        With `schema`, the answer must be JSON of that Pydantic model: it is validated, and
        after a failure the model is asked once more with the validation error shown.

        Raises `BudgetExceeded` when the token cap, the daily budget or the run's budget
        would be exceeded (nothing is sent), `LLMError` when the provider fails for good or
        the output is still invalid after the repair retry, and `ConfigError` when the
        model has no price. All three mean: fail safe, no new research.
        """
        if not messages:
            raise ValueError("messages must not be empty")
        if not (math.isfinite(temperature) and 0.0 <= temperature <= MAX_TEMPERATURE):
            raise ValueError(f"temperature must be in [0, {MAX_TEMPERATURE}], got {temperature}")
        if max_tokens is not None and max_tokens < 1:
            raise ValueError(f"max_tokens must be at least 1, got {max_tokens}")
        model = self._llm.model_for(tier)
        price = self._llm.prices.get(model)
        if price is None:
            raise ConfigError(f"model {model!r} has no price in llm.prices; the call is not made")
        request = ProviderRequest(
            model=model,
            tier=tier,
            messages=with_data_policy(messages),
            max_tokens=max_tokens or self._llm.output_tokens_for(tier),
            timeout_seconds=self._llm.timeout_for(tier),
            schema=schema,
            tools=tuple(tools or ()),
            temperature=temperature,
            thinking=self._llm.thinking.deep if tier == "deep" else self._llm.thinking.quick,
            metadata=FrozenDict(dict(metadata or {})),
        )
        try:
            return self._cached(request, price)
        except BudgetExceeded as exc:
            _log.warning(
                "llm.budget_exceeded",
                agent=request.metadata.get("agent"),
                step=request.metadata.get("step"),
                tier=tier,
                model=model,
                scope=exc.scope,
                limit=exc.limit,
                spent=exc.spent,
            )
            raise

    def _cached(self, request: ProviderRequest, price: ModelPrice) -> LLMResult:
        """`_run` behind the record/replay cache (see `cache_mode`).

        Calls with the same key are serialised, so concurrent identical misses make one
        provider call and all get the recorded answer. In `record` mode each key is re-recorded
        once per gateway; later identical calls replay that fresh recording. Both keep the
        spec's promise (§3 principle 3) that a replay gives the results the recording run saw.
        """
        cache, mode = self._cache, self._cache_mode
        if cache is None or mode == "off":
            return self._run(request, price)
        provider = self._provider.name
        endpoint = str(getattr(self._provider, "endpoint", "") or "")
        key = cache_key(request, provider=provider, endpoint=endpoint)
        with self._key_lock(key):
            return self._cached_locked(request, price, cache, mode, provider, endpoint, key)

    @contextmanager
    def _key_lock(self, key: str) -> Iterator[None]:
        """Hold the lock of `key` only: identical calls wait for each other, different calls
        never do. A key's lock exists while some call holds or waits for it."""
        with self._key_locks_guard:
            lock, users = self._key_locks.get(key, (threading.Lock(), 0))
            self._key_locks[key] = (lock, users + 1)
        try:
            with lock:
                yield
        finally:
            with self._key_locks_guard:
                lock, users = self._key_locks[key]
                if users == 1:
                    del self._key_locks[key]
                else:
                    self._key_locks[key] = (lock, users - 1)

    def _cached_locked(
        self,
        request: ProviderRequest,
        price: ModelPrice,
        cache: LLMCache,
        mode: CacheMode,
        provider: str,
        endpoint: str,
        key: str,
    ) -> LLMResult:
        """`_cached` with the key's lock held.

        A new answer is stored with a compare-and-set against what was stored before the call
        (nothing, or in `record` mode the recording being replaced). If another writer sharing
        the cache stored first, this call adopts the stored answer: every caller and every
        later replay see one answer per key."""
        expected: CacheEntry | None = None
        if mode == "record" and key not in self._recorded:
            try:
                expected = cache.get(key)
            except LLMError:  # an unreadable recording: record mode replaces it
                cache.delete(key)
        else:
            started = self._timer()
            entry = cache.get(key)
            if entry is not None:
                return self._replay(request, entry, started)
            if mode == "replay_only":
                _log.warning(
                    "llm.cache_miss",
                    agent=request.metadata.get("agent"),
                    step=request.metadata.get("step"),
                    key=key,
                )
                raise CacheMiss(
                    f"replay_only: no recorded answer for key {key} (agent="
                    f"{request.metadata.get('agent')!r}, step={request.metadata.get('step')!r}); "
                    "the prompt or the data changed, or the call was never recorded "
                    "(record it with llm.cache.mode read_write or record)",
                    key=key,
                )
        result = self._run(request, price)
        entry = CacheEntry.create(
            key=key,
            request_json=request_json(request, provider=provider, endpoint=endpoint),
            provider=provider,
            model=request.model,
            result=StoredResult(
                content=result.content,
                tool_calls=result.tool_calls,
                finish_reason=result.finish_reason,
                usage=result.usage,
                cost_usd=result.cost_usd,
                attempts=result.attempts,
            ),
            created_at=self._clock.now().astimezone(UTC),
        )
        stored = cache.swap(entry, expected=expected)
        if mode == "record":
            self._recorded.add(key)
        if stored:
            return result
        return self._adopt(request, result, cache.get(key))

    def _adopt(
        self, request: ProviderRequest, result: LLMResult, winner: CacheEntry | None
    ) -> LLMResult:
        """`result` (a paid call) with the answer another writer stored first, so this caller
        and later replays agree. Usage, cost and attempts stay this call's own."""
        if winner is None:  # the winner's entry was pruned meanwhile: keep this answer
            return result
        stored = winner.result()
        _log.info(
            "llm.cache_adopted",
            agent=request.metadata.get("agent"),
            step=request.metadata.get("step"),
            key=winner.key,
            recorded_at=winner.created_at.isoformat(),
        )
        return result.model_copy(
            update={
                "content": stored.content,
                "parsed": self._parse_stored(request, winner.key, stored),
                "tool_calls": stored.tool_calls,
                "finish_reason": stored.finish_reason,
            }
        )

    @staticmethod
    def _parse_stored(request: ProviderRequest, key: str, stored: StoredResult) -> BaseModel | None:
        """The requested schema parsed from a stored answer (`None` without a schema or for
        tool calls); `LLMError` when it no longer fits."""
        schema = request.schema
        if schema is None or stored.tool_calls:
            return None
        try:
            return _parse(schema, stored.content)
        except ValidationError as exc:
            raise LLMError(
                f"cached answer {key} does not match schema {schema.__name__}: {_error_text(exc)}"
            ) from exc

    def _replay(self, request: ProviderRequest, entry: CacheEntry, started: float) -> LLMResult:
        """The stored answer of `entry` as a free result, with a `cache_hit` ledger row.

        Raises `LLMError` when the entry is corrupt or no longer fits the requested schema:
        a cache never guesses, and never falls back to a provider call silently."""
        stored = entry.result()
        parsed = self._parse_stored(request, entry.key, stored)
        now = self._clock.now().astimezone(UTC)
        run = current_run_context()
        latency_ms = (self._timer() - started) * 1000.0
        record = UsageRecord(
            call_id=str(ULID()),
            ts=now,
            day=now.date(),
            run_id=run.run_id if run is not None else None,
            agent=request.metadata.get("agent"),
            step=request.metadata.get("step"),
            tier=request.tier,
            provider=self._provider.name,
            model=request.model,
            cost_usd=0.0,
            latency_ms=latency_ms,
            cache_hit=True,
        )
        self._ledger.record(record)
        _log.info(
            "llm.cache_hit",
            agent=record.agent,
            step=record.step,
            tier=record.tier,
            model=record.model,
            key=entry.key,
            recorded_at=entry.created_at.isoformat(),
            saved_usd=stored.cost_usd,
            latency_ms=latency_ms,
        )
        return LLMResult(
            content=stored.content,
            parsed=parsed,
            usage=Usage(),
            cost_usd=0.0,
            model=request.model,
            latency_ms=latency_ms,
            cache_hit=True,
            tool_calls=stored.tool_calls,
            finish_reason=stored.finish_reason,
            attempts=0,
        )

    def _run(self, request: ProviderRequest, price: ModelPrice) -> LLMResult:
        """Send, validate, cost and record `request` (one repair retry); see `complete`."""
        model, schema = request.model, request.schema
        self._budget.check_max_tokens(request.max_tokens)
        run = current_run_context()
        run_id = run.run_id if run is not None else None
        started = since = self._timer()
        usage, cost, attempts, parsed = Usage(), 0.0, 0, None
        while True:
            attempts += 1
            answer = self._send(request, price, run_id, attempts, since)
            since = answer.finished
            response, error = answer.response, answer.error
            cost += answer.cost_usd
            if response.usage is not None:
                usage += response.usage
            if answer.parsed is not None:
                parsed = answer.parsed
            if error is not None and attempts > REPAIR_RETRIES:
                raise LLMError(
                    f"{model} output does not match schema {schema.__name__ if schema else ''} "
                    f"after {REPAIR_RETRIES} repair retry: {error}"
                ) from answer.validation
            if error is None or schema is None:
                break
            request = replace(
                request, messages=(*request.messages, *_repair_messages(schema, response, error))
            )
        return LLMResult(
            content=response.content,
            parsed=parsed,
            usage=usage,
            cost_usd=cost,
            model=model,
            latency_ms=(answer.finished - started) * 1000.0,
            tool_calls=response.tool_calls,
            finish_reason=response.finish_reason,
            attempts=attempts,
        )

    def _send(
        self,
        request: ProviderRequest,
        price: ModelPrice,
        run_id: str | None,
        attempt: int,
        since: float,
    ) -> "_Answer":
        """One costed, validated and recorded provider answer, retrying transient failures
        with exponential backoff.

        Every try first reserves its upper-bound cost (`BudgetGuard.bound_usd` of the
        provider's `prompt_token_bound` and `max_tokens`) and is refused with
        `BudgetExceeded` when that would cross a cap. Inside the reservation the outcome is
        recorded, with its latency since the timer reading `since` (retries included)
        (Codex A12): an answer at the cost its usage gives (`llm.reservation_overrun`
        at error level when that exceeds the bound), an answer without usage at the bound
        (`usage_unknown`), a failure after delivery (`maybe_billed`) at the bound
        (`no_answer`); a failure before delivery costs nothing.

        Waits `backoff_seconds * 2**(n-1)` seconds (at most `max_backoff_seconds`, at least
        the server's `retry_after`) before retry `n`. After `max_retries` retries the last
        failure is raised as a plain `LLMError`; other errors are never retried. While the
        vendor is marked down (`_OutageGuard`) it raises `LLMError` at once, also mid-retries.
        """
        retry = self._llm.retry
        tries = retry.max_retries + 1
        name = self._provider.name
        for n in range(1, tries + 1):
            self._outage.check(name, request.model)
            now = self._clock.now().astimezone(UTC)
            bound_tokens = self._provider.prompt_token_bound(request)
            bound = self._budget.bound_usd(bound_tokens, request.max_tokens, price)
            with self._budget.reserve(bound, day=now.date(), run_id=run_id):
                try:
                    response = self._provider.complete(request)
                except LLMError as exc:
                    if exc.maybe_billed:
                        since = self._record_lost(request, run_id, attempt, bound, since, exc)
                    if not isinstance(exc, LLMTransientError):
                        raise
                    failure: LLMTransientError | None = exc
                else:
                    failure = None
                    answer = self._answered(request, price, run_id, attempt, bound, since, response)
            if failure is None:
                self._outage.answered()
                return answer
            if self._outage.failed(failure, name):
                self._outage.check(name, request.model)  # raises: no wait, no retry
            if n == tries:
                raise LLMError(
                    f"{name} call to {request.model} failed after {tries} "
                    f"attempt{'s' if tries > 1 else ''}: {failure}"
                ) from failure
            wait = min(retry.backoff_seconds * 2 ** (n - 1), retry.max_backoff_seconds)
            wait = max(wait, failure.retry_after or 0.0)
            _log.warning(
                "llm.retry",
                provider=name,
                model=request.model,
                attempt=n,
                wait_seconds=wait,
                error=str(failure),
            )
            self._sleep(wait)
        raise AssertionError("unreachable: the loop returns or raises")  # pragma: no cover

    def _answered(
        self,
        request: ProviderRequest,
        price: ModelPrice,
        run_id: str | None,
        attempt: int,
        bound: float,
        since: float,
        response: ProviderResponse,
    ) -> "_Answer":
        """Cost, validate and record one provider answer (inside its reservation)."""
        billed_at = self._clock.now().astimezone(UTC)
        known = response.usage
        if known is None:
            cost = bound
            _log.warning(
                "llm.usage_unknown",
                agent=request.metadata.get("agent"),
                step=request.metadata.get("step"),
                model=request.model,
                charged_usd=bound,
            )
        else:
            cost = cost_usd(known, price, billed_at)
            if cost > bound * (1 + 1e-9):
                _log.error(
                    "llm.reservation_overrun",
                    agent=request.metadata.get("agent"),
                    step=request.metadata.get("step"),
                    provider=self._provider.name,
                    model=request.model,
                    reserved_usd=bound,
                    cost_usd=cost,
                    excess_usd=cost - bound,
                    input_tokens=known.prompt_tokens,
                    output_tokens=known.output_tokens,
                )
        schema = request.schema
        parsed, error, validation = None, None, None
        if schema is not None and not response.tool_calls:
            try:
                parsed = _parse(schema, response.content)
            except ValidationError as exc:
                error, validation = _error_text(exc), exc
        status: UsageStatus = (
            "usage_unknown" if known is None else "ok" if error is None else "invalid_output"
        )
        finished = self._timer()
        record = UsageRecord(
            call_id=str(ULID()),
            ts=billed_at,
            day=billed_at.date(),
            run_id=run_id,
            agent=request.metadata.get("agent"),
            step=request.metadata.get("step"),
            tier=request.tier,
            provider=self._provider.name,
            model=request.model,
            input_tokens=known.input_tokens if known else 0,
            cached_input_tokens=known.cached_input_tokens if known else 0,
            cache_write_tokens=known.cache_write_tokens if known else 0,
            output_tokens=known.output_tokens if known else 0,
            reasoning_tokens=known.reasoning_tokens if known else 0,
            cost_usd=cost,
            latency_ms=(finished - since) * 1000.0,
            attempt=attempt,
            status=status,
        )
        self._ledger.record(record)
        _log.info(
            "llm.call",
            agent=record.agent,
            step=record.step,
            tier=record.tier,
            provider=record.provider,
            model=record.model,
            input_tokens=record.input_tokens,
            cached_input_tokens=record.cached_input_tokens,
            output_tokens=record.output_tokens,
            cost_usd=record.cost_usd,
            reserved_usd=bound,
            latency_ms=record.latency_ms,
            attempt=attempt,
            status=record.status,
        )
        return _Answer(response, cost, parsed, error, validation, finished)

    def _record_lost(
        self,
        request: ProviderRequest,
        run_id: str | None,
        attempt: int,
        bound: float,
        since: float,
        exc: LLMError,
    ) -> float:
        """Record an attempt that failed after delivery at its reserved bound (`no_answer`);
        return the timer reading it was recorded at."""
        billed_at = self._clock.now().astimezone(UTC)
        finished = self._timer()
        record = UsageRecord(
            call_id=str(ULID()),
            ts=billed_at,
            day=billed_at.date(),
            run_id=run_id,
            agent=request.metadata.get("agent"),
            step=request.metadata.get("step"),
            tier=request.tier,
            provider=self._provider.name,
            model=request.model,
            cost_usd=bound,
            latency_ms=(finished - since) * 1000.0,
            attempt=attempt,
            status="no_answer",
        )
        self._ledger.record(record)
        _log.warning(
            "llm.no_answer_charged",
            agent=record.agent,
            step=record.step,
            provider=record.provider,
            model=record.model,
            charged_usd=bound,
            error=str(exc),
        )
        return finished


@dataclass(frozen=True)
class _Answer:
    """One recorded provider answer: its cost (USD), the parsed schema instance or the
    validation error text (and exception), and the timer reading when it was recorded."""

    response: ProviderResponse
    cost_usd: float
    parsed: BaseModel | None
    error: str | None
    validation: ValidationError | None
    finished: float


def build_provider(config: AtlasConfig) -> LLMProvider:
    """The provider `config.llm.provider` names, with its key from `config.secrets`.

    In cache mode `replay_only` a missing key is not an error: no call can be made, so an
    `OfflineProvider` with the configured provider's name and endpoint stands in (the cache
    keys of recordings made with the real provider match). In every other mode a missing key
    raises `ConfigError` naming the environment variable.
    """
    replay_only = config.llm.cache.mode == "replay_only"
    if config.llm.provider == "anthropic":
        from atlas.llm.providers.anthropic import AnthropicProvider

        if config.secrets.anthropic_api_key is None:
            if replay_only:
                return OfflineProvider(AnthropicProvider.name)
            raise ConfigError(
                "llm.provider is 'anthropic' but ANTHROPIC_API_KEY is not set (env var or .env)"
            )
        return AnthropicProvider(
            config.secrets.anthropic_api_key,
            prompt_overhead_tokens=config.llm.budgets.prompt_overhead_tokens.anthropic,
        )
    from atlas.llm.providers.openai_compat import OpenAICompatibleProvider

    if config.secrets.deepseek_api_key is None:
        if replay_only:
            return OfflineProvider(OpenAICompatibleProvider.name, config.llm.base_url)
        raise ConfigError(
            "llm.provider is 'openai_compatible' but DEEPSEEK_API_KEY is not set (env var or .env)"
        )
    return OpenAICompatibleProvider(
        config.llm.base_url,
        config.secrets.deepseek_api_key,
        prompt_overhead_tokens=config.llm.budgets.prompt_overhead_tokens.openai_compatible,
    )


def build_gateway(config: AtlasConfig, *, lake: Lake | None = None) -> LLMGateway:
    """A gateway on the configured provider (see `build_provider`).

    With `lake`, usage rows are stored in that lake's DuckDB table `llm_usage` and recorded
    answers in `llm_cache` (the process-wide database of the lake), so budgets and replays
    work across sessions; without it both are in memory. `config.llm.cache.mode` says how the
    cache is used; `off` builds no cache.
    """
    database = get_database(lake) if lake is not None else None
    cache = (
        LLMCache(database, compress_min_bytes=config.llm.cache.compress_min_bytes)
        if config.llm.cache.mode != "off"
        else None
    )
    return LLMGateway(build_provider(config), config, ledger=CostLedger(database), cache=cache)
