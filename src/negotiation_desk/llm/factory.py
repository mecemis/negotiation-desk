"""Turns "provider:model" into a LangChain chat model."""

import importlib
import os
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_ollama import ChatOllama

from negotiation_desk.llm.cli_models import ChatClaudeCli, ChatCodexCli
from negotiation_desk.llm.errors import ModelSetupError

DEFAULT_MODEL = "claude-cli:claude-haiku-5-5"
MAX_OUTPUT_TOKENS = 8_000

PROVIDER_DEFAULTS: dict[str, str | None] = {
    "claude-cli": "claude-haiku-5-5",
    "codex-cli": "gpt-6-luna",
    "ollama": "qwen2.5:7b",
    "anthropic": "claude-haiku-5-5",
    "openai": None,
}


def normalise(spec: str) -> str:
    """Fills in the provider's default model: "ollama" becomes "ollama:qwen2.5:7b"."""
    provider, _, model = spec.partition(":")
    if provider not in PROVIDER_DEFAULTS:
        raise ModelSetupError(f"Unknown model '{spec}'. Use one of: {', '.join(PROVIDER_DEFAULTS)}.")
    name = model or PROVIDER_DEFAULTS[provider]
    if not name:
        raise ModelSetupError(f"Name a model, for example {provider}:<model>.")
    return f"{provider}:{name}"


def create_model(spec: str) -> BaseChatModel:
    provider, _, model = normalise(spec).partition(":")
    builders: dict[str, Callable[[str], BaseChatModel]] = {
        "claude-cli": lambda name: ChatClaudeCli(model=name),
        "codex-cli": lambda name: ChatCodexCli(model=name),
        "ollama": _ollama,
        "anthropic": lambda name: _with_key(
            "langchain_anthropic", "ChatAnthropic", "ANTHROPIC_API_KEY", name
        ),
        "openai": lambda name: _with_key("langchain_openai", "ChatOpenAI", "OPENAI_API_KEY", name),
    }
    return builders[provider](model)


def max_parallel(spec: str) -> int:
    """Local models gain nothing from parallel calls on one GPU."""
    return 1 if spec.startswith("ollama") else 4


def _ollama(name: str) -> BaseChatModel:
    return ChatOllama(model=name, temperature=0.3, num_ctx=8192, num_predict=2_000, keep_alive="60s")


def _with_key(module: str, class_name: str, key: str, name: str) -> BaseChatModel:
    if not os.environ.get(key):
        raise ModelSetupError(f"Set {key}, or use a model that needs no key, such as {DEFAULT_MODEL}.")
    try:
        chat_class: Any = getattr(importlib.import_module(module), class_name)
    except ImportError as error:
        extra = module.removeprefix("langchain_")
        raise ModelSetupError(f"Install the extra first: uv sync --extra {extra}") from error
    model: BaseChatModel = chat_class(model=name, max_tokens=MAX_OUTPUT_TOKENS)
    return model
