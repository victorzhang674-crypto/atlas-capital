"""Custom exceptions for Atlas.

Every Atlas error subclasses `AtlasError`. The kinds are deliberately siblings, not a deeper
tree: a handler that tolerates one kind (say bad vendor data) must never swallow another (say
a look-ahead bug). A kind may have refinements of itself (`BudgetExceeded`,
`CacheMiss` and `LLMTransientError` are `LLMError`s), so a caller that fails safe on the
kind covers them.
"""


class AtlasError(Exception):
    """Base class for every error raised by Atlas code."""


class ConfigError(AtlasError):
    """The configuration is missing, malformed or violates a validation rule."""


class LookAheadError(AtlasError):
    """Code asked for data that was not yet known at the decision's `as_of` cutoff."""


class DataError(AtlasError):
    """Input data is missing, malformed, stale or fails a quality check."""


class LLMError(AtlasError):
    """An LLM call failed, exceeded its budget or returned output that failed validation.

    `maybe_billed` is true when the request reached the vendor and the failure came after it
    (a read timeout, a cut connection, an answer that could not be read): the vendor may have
    charged for it, so the gateway records the attempt at its reserved upper bound."""

    def __init__(self, message: str = "", *, maybe_billed: bool = False) -> None:
        super().__init__(message)
        self.maybe_billed = maybe_billed


class BudgetExceeded(LLMError):
    """An LLM call was refused because it would exceed a budget; callers fail safe (no new
    research). `scope` names the budget (`daily_usd`, `per_run_usd`,
    `per_agent_call_max_tokens`); `limit` and `spent` are in USD, or in tokens for the token
    cap (`spent` is then the tokens asked for)."""

    def __init__(self, message: str, *, scope: str, limit: float, spent: float) -> None:
        super().__init__(message)
        self.scope = scope
        self.limit = limit
        self.spent = spent


class LLMTransientError(LLMError):
    """An LLM call failed in a way worth retrying (rate limit, 5xx, timeout, dropped
    connection). `retry_after` is the server's requested wait in seconds, if it gave one;
    `maybe_billed` as for `LLMError`."""

    def __init__(
        self, message: str, *, retry_after: float | None = None, maybe_billed: bool = False
    ) -> None:
        super().__init__(message, maybe_billed=maybe_billed)
        self.retry_after = retry_after


class CacheMiss(LLMError):
    """A replay-only LLM call found no recorded answer and was refused: replay mode never
    calls a provider. `key` is the cache key that was looked up (see `atlas.llm.cache`)."""

    def __init__(self, message: str, *, key: str) -> None:
        super().__init__(message)
        self.key = key


class OrchestrationError(AtlasError):
    """The fund graph reached an invalid state: two nodes wrote conflicting values to one
    key, a run id is malformed, or a run's checkpoint is missing (resume) or already exists
    (a new run). A failing *agent node* is not this error: the error policy records it in the
    state's `errors` and drops the symbol (`atlas.orchestration.errors`)."""


class BacktestError(AtlasError):
    """A backtest reached a state it cannot continue from (for example the book lost its
    whole NAV in one session)."""


class RiskLimitError(AtlasError):
    """An action would breach a hard risk limit; the action must not go ahead."""


class ComplianceError(AtlasError):
    """An action violates a compliance rule (restricted list, locate, wash sale, ...)."""


class ThesisError(AtlasError):
    """An investment thesis, a kill criterion or a registry transition is invalid: a criterion
    that does not parse (unknown predicate, wrong arity, bad number or date), a lifecycle
    change out of a terminal state, or a publish that contradicts the stored thesis."""


class PodError(AtlasError):
    """A strategy pod is misused or misconfigured: a proposal for another pod or day, an
    enabled pod with no implementation, a book weight that is not finite, or an impossible
    P&L record."""
