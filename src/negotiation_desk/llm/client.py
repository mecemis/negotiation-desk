"""One way to ask any model for a typed answer: retry, fall back, and keep count."""

import asyncio
import logging
from typing import Any, Protocol

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ValidationError

from negotiation_desk.domain.models import Frozen
from negotiation_desk.llm.errors import ModelSetupError, ModelUnreachable, QuotaExhausted, UnusableAnswer
from negotiation_desk.llm.prompts import Prompt
from negotiation_desk.llm.schema import strict_schema

log = logging.getLogger(__name__)

# USD per million tokens: input, cache read, cache write, output.
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.01, 0.125, 0.50),
    "claude-sonnet-5-6": (2.00, 0.10, 2.50, 10.00),
}
_PER_TOKEN = 1_000_000
_ATTEMPTS = 2


class Usage(Frozen):
    model: str
    input_tokens: int  # the total, cached tokens included
    cache_read_tokens: int
    cache_write_tokens: int
    output_tokens: int
    cost_usd: float


class Llm(Protocol):
    async def structured[T: BaseModel](
        self, prompt: Prompt, messages: list[BaseMessage], schema: type[T]
    ) -> tuple[T, Usage]: ...


class UnusableOutput(Exception):  # noqa: N818
    """The model answered, but not with what the schema asks for."""


class LangChainLlm:
    def __init__(
        self, primary: BaseChatModel, fallback: BaseChatModel | None = None, max_parallel: int = 4
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._slots = asyncio.Semaphore(max_parallel)

    async def structured[T: BaseModel](
        self, prompt: Prompt, messages: list[BaseMessage], schema: type[T]
    ) -> tuple[T, Usage]:
        chain = _chain(self._primary, prompt, schema)
        if self._fallback:
            chain = chain.with_fallbacks([_chain(self._fallback, prompt, schema)])
        try:
            async with self._slots:
                answer, usage = await chain.ainvoke(messages, {"run_name": prompt.label})
        except (QuotaExhausted, ModelSetupError):
            raise
        except UnusableOutput as error:
            raise UnusableAnswer(f"no usable answer for {prompt.name}: {error}") from error
        except Exception as error:
            raise ModelUnreachable(f"no answer for {prompt.name}: {error}") from error
        return answer, usage


def _chain[T: BaseModel](
    model: BaseChatModel, prompt: Prompt, schema: type[T]
) -> Runnable[Any, tuple[T, Usage]]:
    caches = model._llm_type == "anthropic-chat"

    def with_system(messages: list[BaseMessage]) -> list[BaseMessage]:
        if not caches:
            return [SystemMessage(prompt.text), *messages]
        return [SystemMessage([_cached(prompt.text)]), *_mark_last_stable(messages)]

    def unpack(result: Any) -> tuple[T, Usage]:
        try:
            answer = schema.model_validate(result["parsed"])
        except ValidationError as error:
            raise UnusableOutput(str(error)) from error
        return answer, _usage(result["raw"])

    structured = model.with_structured_output(strict_schema(schema), method="json_schema", include_raw=True)
    chain: Runnable[Any, tuple[T, Usage]] = RunnableLambda(with_system) | structured | RunnableLambda(unpack)
    return chain.with_retry(
        retry_if_exception_type=(UnusableOutput, OSError),
        stop_after_attempt=_ATTEMPTS,
        wait_exponential_jitter=False,  # API clients already back off on their own
    )


def _cached(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}


def _mark_last_stable(messages: list[BaseMessage]) -> list[BaseMessage]:
    """The final message changes on every call, so the cache ends at the one before it."""
    if len(messages) < 2:
        return messages
    stable = messages[-2]
    return [*messages[:-2], stable.model_copy(update={"content": [_cached(stable.text)]}), messages[-1]]


def _usage(raw: AIMessage) -> Usage:
    metadata: dict[str, Any] = dict(raw.usage_metadata or {})
    details = metadata.get("input_token_details") or {}
    model = str(raw.response_metadata.get("model_name") or raw.response_metadata.get("model") or "unknown")
    read, write = details.get("cache_read") or 0, details.get("cache_creation") or 0
    tokens_in, tokens_out = metadata.get("input_tokens", 0), metadata.get("output_tokens", 0)
    reported = raw.response_metadata.get("total_cost_usd")
    cost = reported if reported is not None else cost_of(model, tokens_in, read, write, tokens_out)
    return Usage(
        model=model,
        input_tokens=tokens_in,
        cache_read_tokens=read,
        cache_write_tokens=write,
        output_tokens=tokens_out,
        cost_usd=float(cost),
    )


def cost_of(model: str, input_tokens: int, cache_read: int, cache_write: int, output_tokens: int) -> float:
    """Zero for models without a listed price, such as local ones."""
    if model not in PRICES:
        log.debug("no price for %s, counting it as free", model)
        return 0.0
    price_in, price_read, price_write, price_out = PRICES[model]
    fresh = input_tokens - cache_read - cache_write
    total = fresh * price_in + cache_read * price_read + cache_write * price_write + output_tokens * price_out
    return total / _PER_TOKEN
