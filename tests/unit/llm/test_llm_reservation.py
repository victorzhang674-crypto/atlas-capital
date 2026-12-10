"""Budget reservations are an upper bound of the bill, and the ledger reconciles calls whose
usage is unknown or above the reservation (Phase 4 checkpoint Tier 3, Codex A12)."""

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, time
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from llm_helpers import OFF_PEAK, PEAK
from pydantic import BaseModel, SecretStr

from atlas.core.config import (
    AtlasConfig,
    LLMBudgets,
    LLMConfig,
    ModelPrice,
    PriceWindow,
    PromptOverheadTokens,
    Secrets,
)
from atlas.core.errors import BudgetExceeded, LLMError, LLMTransientError
from atlas.llm import FakeLLM, FakeReply, LLMGateway
from atlas.llm.budget import BudgetGuard
from atlas.llm.cost import CostLedger, max_rates
from atlas.llm.providers.anthropic import AnthropicProvider
from atlas.llm.providers.offline import OfflineProvider
from atlas.llm.providers.openai_compat import OpenAICompatibleProvider
from atlas.llm.schemas import (
    Message,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    ToolSpec,
    Usage,
    serialized_prompt_bytes,
)

MakeGateway = Callable[..., LLMGateway]

# A model whose 8000 output tokens cost exactly 1 USD and whose prompt is free.
DOLLAR_MODEL = ModelPrice(input=0.0, output=125.0)


def dollar_config(**budgets: float) -> AtlasConfig:
    values = {"daily_usd": 5.0, "per_run_usd": 25.0, **budgets}
    return AtlasConfig(
        llm=LLMConfig(
            budgets=LLMBudgets(**values),  # type: ignore[arg-type]
            prices={**LLMConfig().prices, "deepseek-flash": DOLLAR_MODEL},
        )
    )


def request(*messages: Message, **kwargs: Any) -> ProviderRequest:
    return ProviderRequest(
        model=kwargs.pop("model", "deepseek-flash"),
        tier=kwargs.pop("tier", "quick"),
        messages=messages or (Message.user("hi"),),
        max_tokens=kwargs.pop("max_tokens", 2000),
        timeout_seconds=1.0,
        **kwargs,
    )


class Verdict(BaseModel):
    """A tiny structured answer."""

    rating: str


SPEC = ToolSpec(
    name="lookup",
    description="Look one thing up.",
    parameters={"type": "object", "properties": {"q": {"type": "string"}}},
)


# --- The upper bound of one attempt ------------------------------------------------------


def test_max_rates_are_the_highest_rates_of_any_window() -> None:
    price = ModelPrice(
        input=0.15,
        cached_input=0.003,
        output=0.6,
        windows=(
            PriceWindow(
                days=("mon",),
                start=time(1, 0),
                end=time(4, 0),
                input=0.3,
                cached_input=0.006,
                output=1.2,
            ),
        ),
    )
    rates = max_rates(price)
    assert (rates.input, rates.output) == (0.3, 1.2)
    # cache writes can cost more than the input rate: a prompt token is bounded by the highest
    claude = ModelPrice(input=4.0, cached_input=0.2, cache_write=5.0, output=20.0)
    assert max_rates(claude).prompt == 5.0
    assert max_rates(price).prompt == 0.3


def test_the_bound_charges_every_prompt_token_and_max_tokens_at_the_highest_rates() -> None:
    guard = BudgetGuard(LLMBudgets(), CostLedger())
    price = LLMConfig().prices["deepseek-flash"]  # peak 0.3 input, 1.2 output per 1M
    # 1000 prompt tokens x 0.3 + 2000 output tokens x 1.2 = 2700 per 1M, at any hour
    assert guard.bound_usd(1000, 2000, price) == pytest.approx(2700e-6, rel=1e-12)


def test_the_generic_bound_counts_utf8_bytes_of_everything_sent() -> None:
    plain = request(Message.user("hi"))
    accented = request(Message.user("hé"))  # é is two UTF-8 bytes, one character
    assert serialized_prompt_bytes(accented) == serialized_prompt_bytes(plain) + 1
    with_schema = request(Message.user("hi"), schema=Verdict)
    schema_bytes = len(json.dumps(Verdict.model_json_schema()))
    assert (
        serialized_prompt_bytes(with_schema)
        == serialized_prompt_bytes(plain) - len("null") + schema_bytes
    )
    with_tool = request(Message.user("hi"), tools=(SPEC,))
    assert serialized_prompt_bytes(with_tool) > serialized_prompt_bytes(plain) + len(
        SPEC.description
    )
    call = Message.assistant(
        "", tool_calls=(ToolCall(id="c1", name="lookup", arguments={"q": "x" * 50}),)
    )
    assert (
        serialized_prompt_bytes(request(Message.user("hi"), call))
        > serialized_prompt_bytes(plain) + 50
    )


def openai(overhead: int = 1024) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        "https://api.deepseek.com", SecretStr("sk-test"), prompt_overhead_tokens=overhead
    )


def test_openai_bound_is_the_utf8_body_plus_the_template_overhead() -> None:
    provider = openai(overhead=700)
    req = request(Message.system("rules"), Message.user("hé " * 40), schema=Verdict, tools=(SPEC,))
    body = json.dumps(provider._body(req), ensure_ascii=False).encode()
    assert provider.prompt_token_bound(req) == len(body) + 700
    # the JSON Schema written into the system text is part of the bound
    assert provider.prompt_token_bound(req) > provider.prompt_token_bound(
        request(Message.system("rules"), Message.user("hé " * 40), tools=(SPEC,))
    ) + len(json.dumps(Verdict.model_json_schema()))


def test_anthropic_bound_covers_system_messages_tools_and_the_output_format() -> None:
    provider = AnthropicProvider(client=SimpleNamespace(), prompt_overhead_tokens=900)
    req = request(Message.system("rules"), Message.user("question"), schema=Verdict, tools=(SPEC,))
    kwargs = provider._kwargs(req)
    kwargs.pop("timeout")
    assert (
        provider.prompt_token_bound(req)
        == len(json.dumps(kwargs, ensure_ascii=False).encode()) + 900
    )
    assert provider.prompt_token_bound(req) > provider.prompt_token_bound(
        request(Message.system("rules"), Message.user("question"))
    )


def test_offline_and_fake_providers_use_the_generic_bound() -> None:
    req = request(Message.user("question"), schema=Verdict)
    assert FakeLLM().prompt_token_bound(req) == serialized_prompt_bytes(req)
    assert OfflineProvider("openai_compatible").prompt_token_bound(req) == serialized_prompt_bytes(
        req
    )


def test_build_provider_passes_the_configured_overheads() -> None:
    from atlas.llm.gateway import build_provider

    config = AtlasConfig(
        llm=LLMConfig(
            budgets=LLMBudgets(
                prompt_overhead_tokens=PromptOverheadTokens(openai_compatible=11, anthropic=22)
            )
        ),
        secrets=Secrets(deepseek_api_key=SecretStr("sk-test-not-real")),
    )
    provider = build_provider(config)
    req = request(Message.user("hi"))
    assert provider.prompt_token_bound(req) == serialized_body_bytes(provider, req) + 11


def serialized_body_bytes(provider: Any, req: ProviderRequest) -> int:
    return len(json.dumps(provider._body(req), ensure_ascii=False).encode())


# --- The reservation is the bound, and the caps hold ---------------------------------------


class Bounded(FakeLLM):
    """A FakeLLM whose prompt bound the test sets."""

    def __init__(self, bound: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.bound = bound

    def prompt_token_bound(self, request: ProviderRequest) -> int:
        return self.bound


def test_the_gateway_reserves_the_providers_bound(make_gateway: MakeGateway) -> None:
    # 1,000,000 prompt tokens at the peak 0.3 = 0.30 USD, + 8000 x 1.2 / 1M = 0.0096 USD
    provider = Bounded(1_000_000, default="ok")
    gateway = make_gateway(provider, AtlasConfig(llm=LLMConfig(budgets=LLMBudgets(daily_usd=0.3))))
    with pytest.raises(BudgetExceeded, match=r"may cost up to 0\.3096 USD"):
        gateway.complete([Message.user("hi")])
    assert provider.calls == []
    provider.bound = 100  # a small prompt fits
    assert gateway.complete([Message.user("hi")]).content == "ok"


def test_the_reservation_does_not_depend_on_the_hour(make_gateway: MakeGateway, clock: Any) -> None:
    gateway = make_gateway(
        FakeLLM(default="ok"), AtlasConfig(llm=LLMConfig(budgets=LLMBudgets(daily_usd=0.0096)))
    )
    for ts in (OFF_PEAK, PEAK):  # 8000 output tokens at the peak rate 1.2 = 0.0096 USD alone
        clock.ts = ts
        with pytest.raises(BudgetExceeded, match="daily_usd"):
            gateway.complete([Message.user("hi")])


def test_three_dollar_calls_never_cross_a_two_and_a_half_dollar_cap(
    make_gateway: MakeGateway, clock: Any
) -> None:
    # Each call may cost up to 1 USD (8000 output tokens at 125 USD per 1M) and costs exactly that.
    fake = FakeLLM(default=FakeReply(content="ok", usage=Usage(input_tokens=5, output_tokens=8000)))
    gateway = make_gateway(fake, dollar_config(daily_usd=2.5))
    gateway.complete([Message.user("hi")])
    gateway.complete([Message.user("hi")])
    with pytest.raises(BudgetExceeded, match="daily_usd") as excinfo:
        gateway.complete([Message.user("hi")])  # 2 USD spent + up to 1 USD more > 2.5
    assert excinfo.value.spent == pytest.approx(2.0, abs=1e-9)
    assert len(fake.calls) == 2
    spent = gateway.ledger.spent_on(OFF_PEAK.date())
    assert spent == pytest.approx(2.0, abs=1e-9)
    assert spent <= 2.5  # the cap was never crossed


# --- Reconciliation ---------------------------------------------------------------------------


def test_usage_above_the_reservation_is_billed_as_reported_and_logged(
    make_gateway: MakeGateway, caplog: pytest.LogCaptureFixture
) -> None:
    # The provider reports 2M prompt tokens for a prompt bounded far lower: the bill is what it
    # reports, the overrun is logged at error level, and the next call sees the spend.
    fake = FakeLLM(
        default=FakeReply(content="ok", usage=Usage(input_tokens=2_000_000, output_tokens=10))
    )
    gateway = make_gateway(fake, AtlasConfig(llm=LLMConfig(budgets=LLMBudgets(daily_usd=0.305))))
    with caplog.at_level(logging.INFO):
        result = gateway.complete([Message.user("hi")])
    expected = (2_000_000 * 0.15 + 10 * 0.6) / 1e6
    assert result.cost_usd == pytest.approx(expected, rel=1e-12)
    (row,) = gateway.ledger.records()
    assert (row.status, row.cost_usd) == ("ok", pytest.approx(expected, rel=1e-12))
    overrun = [r for r in caplog.records if "llm.reservation_overrun" in r.getMessage()]
    assert overrun and overrun[0].levelno == logging.ERROR
    assert "excess_usd" in overrun[0].getMessage()
    with pytest.raises(BudgetExceeded, match="daily_usd"):
        gateway.complete([Message.user("hi")])  # 0.3 spent + up to 0.0096 more > 0.305
    assert len(fake.calls) == 1


def test_unknown_usage_is_charged_at_the_reservation(make_gateway: MakeGateway) -> None:
    fake = FakeLLM(default=FakeReply(content="ok", usage_unknown=True))
    gateway = make_gateway(fake, dollar_config())
    result = gateway.complete([Message.user("hi")])
    (row,) = gateway.ledger.records()
    assert row.status == "usage_unknown"
    assert row.cost_usd == pytest.approx(1.0, rel=1e-12)  # the whole bound: 8000 x 125 / 1M
    assert (row.input_tokens, row.output_tokens) == (0, 0)
    assert result.cost_usd == pytest.approx(1.0, rel=1e-12)
    assert result.content == "ok"


def test_unknown_usage_on_an_invalid_answer_still_repairs(make_gateway: MakeGateway) -> None:
    fake = FakeLLM()
    fake.add(None, None, FakeReply(content="not json", usage_unknown=True), '{"rating": "buy"}')
    gateway = make_gateway(fake, dollar_config())
    result = gateway.complete([Message.user("hi")], schema=Verdict)
    assert result.parsed == Verdict(rating="buy")
    first, second = gateway.ledger.records()
    assert (first.attempt, first.status) == (1, "usage_unknown")
    assert (second.attempt, second.status) == (2, "ok")


def test_a_timeout_after_delivery_is_charged_at_the_reservation(
    make_gateway: MakeGateway, sleeps: list[float]
) -> None:
    fake = FakeLLM()
    fake.add(None, None, LLMTransientError("read timeout", maybe_billed=True), "ok")
    gateway = make_gateway(fake, dollar_config())
    assert gateway.complete([Message.user("hi")]).content == "ok"
    lost, answered = gateway.ledger.records()
    assert (lost.status, lost.attempt, lost.cost_usd) == ("no_answer", 1, pytest.approx(1.0))
    assert (lost.input_tokens, lost.output_tokens) == (0, 0)
    assert answered.status == "ok"
    assert sleeps == [1.0]
    # the lost attempt is spend, not a paid answer
    assert gateway.ledger.cache_counts() == (0, 1)


def test_a_failure_before_delivery_charges_nothing(make_gateway: MakeGateway) -> None:
    fake = FakeLLM()
    fake.add(None, None, LLMTransientError("HTTP 429"), LLMTransientError("connect"), "ok")
    gateway = make_gateway(fake, dollar_config())
    gateway.complete([Message.user("hi")])
    assert [r.status for r in gateway.ledger.records()] == ["ok"]


def test_every_retry_is_budget_checked(make_gateway: MakeGateway) -> None:
    # The first attempt may have been billed (1 USD charged); the retry would cross the cap.
    fake = FakeLLM()
    fake.add(None, None, LLMTransientError("read timeout", maybe_billed=True), "ok")
    gateway = make_gateway(fake, dollar_config(daily_usd=1.5))
    with pytest.raises(BudgetExceeded, match="daily_usd"):
        gateway.complete([Message.user("hi")])
    assert len(fake.calls) == 1
    assert gateway.ledger.spent_on(OFF_PEAK.date()) == pytest.approx(1.0)


def test_a_non_transient_failure_after_delivery_is_charged_too(make_gateway: MakeGateway) -> None:
    fake = FakeLLM()
    fake.add(None, None, LLMError("unreadable answer", maybe_billed=True))
    gateway = make_gateway(fake, dollar_config())
    with pytest.raises(LLMError, match="unreadable answer"):
        gateway.complete([Message.user("hi")])
    (row,) = gateway.ledger.records()
    assert (row.status, row.cost_usd) == ("no_answer", pytest.approx(1.0))


def test_usage_summary_counts_lost_attempts_as_cost_not_as_calls_paid(
    make_gateway: MakeGateway,
) -> None:
    fake = FakeLLM()
    fake.add(None, None, LLMTransientError("read timeout", maybe_billed=True), "ok")
    gateway = make_gateway(fake, dollar_config())
    gateway.complete([Message.user("hi")])
    (total,) = gateway.ledger.usage_summary()
    assert total.paid == 1
    assert total.cost_usd == pytest.approx(1.0 + gateway.ledger.records()[1].cost_usd)


# --- Providers report unknown usage and possibly billed failures ------------------------------


def openai_with(handler: Callable[[httpx.Request], httpx.Response]) -> OpenAICompatibleProvider:
    return OpenAICompatibleProvider(
        "https://api.deepseek.com",
        SecretStr("sk-test"),
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def answer(**payload: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _request: httpx.Response(200, json=payload)


CHOICE = {"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}


def test_openai_answer_without_usage_has_unknown_usage() -> None:
    response = openai_with(answer(choices=[CHOICE])).complete(request())
    assert (response.content, response.usage) == ("ok", None)


def test_openai_answer_with_unreadable_usage_has_unknown_usage() -> None:
    usage = {"prompt_tokens": "many", "completion_tokens": 3}
    response = openai_with(answer(choices=[CHOICE], usage=usage)).complete(request())
    assert response.usage is None


def test_openai_unreadable_answer_may_have_been_billed() -> None:
    with pytest.raises(LLMError, match="unexpected answer") as excinfo:
        openai_with(answer(nothing=True)).complete(request())
    assert excinfo.value.maybe_billed is True


@pytest.mark.parametrize(
    ("error", "billed"),
    [
        (httpx.ReadTimeout("slow"), True),
        (httpx.ReadError("cut"), True),
        (httpx.RemoteProtocolError("closed"), True),
        (httpx.ConnectTimeout("no route"), False),
        (httpx.ConnectError("refused"), False),
        (httpx.PoolTimeout("busy"), False),
        (httpx.WriteTimeout("stuck"), False),
    ],
)
def test_openai_transport_failures_say_whether_the_request_was_delivered(
    error: httpx.TransportError, billed: bool
) -> None:
    def fail(_request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(LLMTransientError) as excinfo:
        openai_with(fail).complete(request())
    assert excinfo.value.maybe_billed is billed


@pytest.mark.parametrize("status", [429, 500, 503])
def test_openai_error_statuses_are_not_billed(status: int) -> None:
    with pytest.raises(LLMTransientError) as excinfo:
        openai_with(lambda _r: httpx.Response(status, text="busy")).complete(request())
    assert excinfo.value.maybe_billed is False


def test_errors_are_not_billed_unless_said() -> None:
    assert LLMError("x").maybe_billed is False
    assert LLMTransientError("x").maybe_billed is False
    assert BudgetExceeded("x", scope="daily_usd", limit=1.0, spent=0.0).maybe_billed is False


class _Messages:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome

    def create(self, **_kwargs: Any) -> Any:
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


def claude(outcome: Any) -> AnthropicProvider:
    return AnthropicProvider(client=SimpleNamespace(messages=_Messages(outcome)))


def claude_message(usage: Any) -> Any:
    return SimpleNamespace(
        stop_reason="end_turn",
        stop_details=None,
        usage=usage,
        content=[SimpleNamespace(type="text", text="ok")],
        model="claude-haiku-5-5",
    )


def test_anthropic_answer_without_usage_has_unknown_usage() -> None:
    response = claude(claude_message(None)).complete(request(model="claude-haiku-5-5"))
    assert (response.content, response.usage) == ("ok", None)


def test_anthropic_timeouts_may_have_been_billed_but_connect_errors_not() -> None:
    import anthropic

    http_request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    timeout = anthropic.APITimeoutError(request=http_request)
    timeout.__cause__ = httpx.ReadTimeout("slow")
    with pytest.raises(LLMTransientError) as excinfo:
        claude(timeout).complete(request(model="claude-haiku-5-5"))
    assert excinfo.value.maybe_billed is True
    refused = anthropic.APIConnectionError(request=http_request)
    refused.__cause__ = httpx.ConnectError("refused")
    with pytest.raises(LLMTransientError) as excinfo:
        claude(refused).complete(request(model="claude-haiku-5-5"))
    assert excinfo.value.maybe_billed is False


def test_a_provider_answer_without_usage_is_a_valid_response() -> None:
    assert ProviderResponse(content="ok", usage=None, model="m").usage is None


def test_reservations_are_released_after_reconciliation(make_gateway: MakeGateway) -> None:
    fake = FakeLLM(default=FakeReply(content="ok", usage_unknown=True))
    gateway = make_gateway(fake, dollar_config(daily_usd=3.0))
    gateway.complete([Message.user("hi")])
    gateway.complete([Message.user("hi")])
    gateway.complete([Message.user("hi")])  # 2 charged + 1 reserved == 3: allowed
    with pytest.raises(BudgetExceeded):
        gateway.complete([Message.user("hi")])
    assert gateway.ledger.spent_on(OFF_PEAK.date()) == pytest.approx(3.0)
    assert datetime(2026, 11, 7, tzinfo=UTC).date() == OFF_PEAK.date()
