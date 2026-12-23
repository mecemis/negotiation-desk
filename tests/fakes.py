"""Test doubles that never touch the network."""

from collections.abc import Callable
from typing import Any

from langchain_core.messages import BaseMessage

from negotiation_desk.llm.client import Usage
from negotiation_desk.llm.prompts import Prompt


class FakeLlm:
    """Answers by prompt name. An answer is an object, an exception, a list, or a function."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.calls: list[tuple[str, list[str]]] = []

    async def structured(
        self, prompt: Prompt, messages: list[BaseMessage], schema: type
    ) -> tuple[Any, Usage]:
        texts = [m.text for m in messages]
        self.calls.append((prompt.name, texts))
        answer = self.answers[prompt.name]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Callable) and not isinstance(answer, type):
            answer = answer("\n".join(texts))
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, schema)
        return answer, usage()

    def texts(self, name: str) -> list[list[str]]:
        return [t for n, t in self.calls if n == name]


def usage(cost: float = 0.001) -> Usage:
    return Usage(
        model="fake",
        input_tokens=100,
        cache_read_tokens=0,
        cache_write_tokens=0,
        output_tokens=10,
        cost_usd=cost,
    )
