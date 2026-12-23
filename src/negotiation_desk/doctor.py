"""Shows which models this computer can use. Never sends a prompt, so it costs no quota."""

import asyncio
import os
import shutil
import tempfile
from importlib.util import find_spec
from pathlib import Path

import ollama

from negotiation_desk.domain.models import Frozen
from negotiation_desk.llm.factory import PROVIDER_DEFAULTS
from negotiation_desk.llm.process import run_process

_TIMEOUT_S = 20


class Check(Frozen):
    provider: str
    ready: bool
    detail: str


async def run_checks() -> list[Check]:
    return list(
        await asyncio.gather(
            _cli("claude-cli", ["claude", "auth", "status"]),
            _cli("codex-cli", ["codex", "login", "status"]),
            _ollama(),
            _api("anthropic", "ANTHROPIC_API_KEY"),
            _api("openai", "OPENAI_API_KEY"),
        )
    )


async def _cli(provider: str, status_command: list[str]) -> Check:
    program = status_command[0]
    if shutil.which(program) is None:
        return Check(provider=provider, ready=False, detail=f"{program} is not installed")
    try:
        with tempfile.TemporaryDirectory(prefix="desk-") as folder:
            result = await run_process(status_command, "", Path(folder), _TIMEOUT_S)
    except TimeoutError:
        return Check(provider=provider, ready=False, detail=f"{program} did not respond")
    if result.code:
        return Check(provider=provider, ready=False, detail=f"open `{program}` once and log in")
    return Check(provider=provider, ready=True, detail="logged in")


async def _ollama() -> Check:
    model = PROVIDER_DEFAULTS["ollama"]
    try:
        async with asyncio.timeout(_TIMEOUT_S):
            listed = await ollama.AsyncClient().list()
    except (OSError, ollama.ResponseError):
        return Check(provider="ollama", ready=False, detail="Ollama is not running")
    if model not in {m.model for m in listed.models}:
        return Check(provider="ollama", ready=False, detail=f"run `ollama pull {model}`")
    return Check(provider="ollama", ready=True, detail=f"{model} is installed")


async def _api(provider: str, key: str) -> Check:
    if not os.environ.get(key):
        return Check(provider=provider, ready=False, detail=f"{key} is not set (optional)")
    if find_spec(f"langchain_{provider}") is None:
        return Check(provider=provider, ready=False, detail=f"run `uv sync --extra {provider}`")
    return Check(provider=provider, ready=True, detail=f"{key} is set")
