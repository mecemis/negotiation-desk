import json
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel

from negotiation_desk.llm.cli_models import JsonSchemaChatModel
from negotiation_desk.llm.client import LangChainLlm, cost_of
from negotiation_desk.llm.errors import ModelUnavailable, ModelUnreachable, QuotaExhausted, UnusableAnswer
from negotiation_desk.llm.prompts import PROMPT_NAMES, Prompt, load_prompt

PROMPT = Prompt(name="test", version="1", text="Be brief.")


class Answer(BaseModel):
    text: str


class Scripted(JsonSchemaChatModel):
    """A real LangChain chat model with canned answers."""

    model: str = "scripted"
    script: list[Any]
    calls: list[int] = []  # noqa: RUF012

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(1)
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, Exception):
            raise step
        message = AIMessage(
            step,
            usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
            response_metadata={"model_name": self.model, "total_cost_usd": 0.01},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


GOOD = json.dumps({"text": "hi"})


async def ask(primary: BaseChatModel, fallback: BaseChatModel | None = None):
    return await LangChainLlm(primary, fallback).structured(PROMPT, [HumanMessage("Hello")], Answer)


async def test_returns_a_validated_object_and_usage():
    answer, usage = await ask(Scripted(script=[GOOD]))
    assert answer == Answer(text="hi")
    assert (usage.model, usage.input_tokens, usage.cost_usd) == ("scripted", 100, 0.01)


async def test_unusable_output_is_retried_once():
    model = Scripted(script=['{"wrong": 1}', GOOD], calls=[])
    answer, _ = await ask(model)
    assert answer.text == "hi"
    assert len(model.calls) == 2


async def test_falls_back_when_primary_fails_and_bills_the_fallback_model():
    primary = Scripted(script=[ConnectionError("down")])
    _, usage = await ask(primary, Scripted(model="backup", script=[GOOD]))
    assert usage.model == "backup"


async def test_quota_is_not_retried_but_may_use_the_fallback():
    primary = Scripted(script=[QuotaExhausted("full")], calls=[])
    _, usage = await ask(primary, Scripted(model="backup", script=[GOOD]))
    assert usage.model == "backup"
    assert len(primary.calls) == 1


async def test_raises_model_unavailable_when_nothing_is_left():
    with pytest.raises(ModelUnavailable):
        await ask(Scripted(script=[ConnectionError("down")]), Scripted(script=["not json"]))


async def test_quota_without_a_fallback_is_reported_as_quota():
    with pytest.raises(QuotaExhausted):
        await ask(Scripted(script=[QuotaExhausted("full")]))


async def test_an_outage_and_a_useless_answer_are_told_apart():
    with pytest.raises(ModelUnreachable):
        await ask(Scripted(script=[ConnectionError("down")]))
    with pytest.raises(UnusableAnswer):
        await ask(Scripted(script=["not json"]))


def test_cost_uses_cached_price_for_cached_tokens():
    cost = cost_of(
        "claude-haiku-5-5", input_tokens=10_000, cache_read=8_000, cache_write=0, output_tokens=1_000
    )
    assert cost == pytest.approx(0.00078)


def test_every_prompt_file_has_a_version():
    for name in PROMPT_NAMES:
        prompt = load_prompt(name)
        assert prompt.version
        assert len(prompt.text) > 50
