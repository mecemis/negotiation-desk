"""LangChain chat models that run on a local Claude Code or Codex login. No API key needed.

Both CLIs start with every tool switched off and in an empty directory, so text written by a
supplier can never make them run a command or read a file.
"""

import asyncio
import json
import re
import shutil
import tempfile
from abc import abstractmethod
from operator import itemgetter
from pathlib import Path
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage
from langchain_core.messages.ai import InputTokenDetails, UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda, RunnableParallel, RunnablePassthrough

from negotiation_desk.llm.errors import ModelSetupError, QuotaExhausted
from negotiation_desk.llm.process import ProcessResult, run_process

_QUOTA = re.compile(
    r"(?:usage|session|weekly|5-hour|rate|spend) limit|hit your (?:\w+ ){0,3}limit|limit reached"
    r"|out of (?:extra )?usage|usage credits|quota exceeded|credit balance is too low",
    re.IGNORECASE,
)
_LOGIN = re.compile(r"not logged in|/login|codex login|unauthorized|invalid api key", re.IGNORECASE)
_DISABLED_CODEX_FEATURES = ("shell_tool", "unified_exec", "apps", "plugins", "multi_agent")


class JsonSchemaChatModel(BaseChatModel):
    """Structured output for models that take a JSON schema per call."""

    def with_structured_output(
        self, schema: Any, *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[LanguageModelInput, Any]:
        bound = self.bind(response_schema=schema)
        parse = RunnableLambda(lambda message: _parse_json(message.text))
        if not include_raw:
            return bound | parse
        return RunnableParallel(raw=bound) | RunnablePassthrough.assign(parsed=itemgetter("raw") | parse)


def _parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


class _CliChatModel(JsonSchemaChatModel):
    model: str
    timeout_s: float = 180

    @property
    @abstractmethod
    def _program(self) -> str: ...

    @property
    @abstractmethod
    def _install_hint(self) -> str: ...

    @abstractmethod
    async def _call(self, messages: list[BaseMessage], schema: dict[str, Any], cwd: Path) -> AIMessage: ...

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        if shutil.which(self._program) is None:
            raise ModelSetupError(self._install_hint)
        with tempfile.TemporaryDirectory(prefix="desk-") as folder:
            message = await self._call(messages, kwargs["response_schema"], Path(folder))
        return ChatResult(generations=[ChatGeneration(message=message)])

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return asyncio.run(self._agenerate(messages, stop, None, **kwargs))

    def _raise_for_failure(self, result: ProcessResult, detail: str) -> None:
        text = detail or result.stderr.strip() or result.stdout.strip()
        everything = "\n".join((detail, result.stderr, result.stdout))
        if quota := _QUOTA.search(everything):
            around = everything[max(0, quota.start() - 100) : quota.end() + 200]
            raise QuotaExhausted(f"{self._program}: {around.strip()}")
        if _LOGIN.search(everything):
            raise ModelSetupError(f"Open `{self._program}` once and log in, then try again.")
        raise ConnectionError(f"{self._program} failed (exit {result.code}): {text[-300:]}")

    def _message(self, content: str, usage: dict[str, int], cost: float | None) -> AIMessage:
        metadata: dict[str, Any] = {"model_name": self.model}
        if cost is not None:
            metadata["total_cost_usd"] = cost
        total_in, out = usage["input"], usage["output"]
        return AIMessage(
            content,
            usage_metadata=UsageMetadata(
                input_tokens=total_in,
                output_tokens=out,
                total_tokens=total_in + out,
                input_token_details=InputTokenDetails(
                    cache_read=usage["read"], cache_creation=usage["write"]
                ),
            ),
            response_metadata=metadata,
        )


class ChatClaudeCli(_CliChatModel):
    @property
    def _llm_type(self) -> str:
        return "claude-cli"

    @property
    def _program(self) -> str:
        return "claude"

    @property
    def _install_hint(self) -> str:
        return "Claude Code is not installed. Install it and log in, or choose another --model."

    async def _call(self, messages: list[BaseMessage], schema: dict[str, Any], cwd: Path) -> AIMessage:
        system, prompt = _as_text(messages)
        argv = [
            "claude", "-p",
            "--model", self.model,
            "--effort", "low",
            "--safe-mode",
            "--settings", '{"disableAllHooks":true}',
            "--tools", "",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--no-session-persistence",
            "--system-prompt", system,
            "--json-schema", json.dumps(schema),
            "--output-format", "json",
        ]  # fmt: skip
        result = await run_process(argv, prompt, cwd, self.timeout_s, drop_env=("ANTHROPIC_API_KEY",))
        body = _parse_json(result.stdout)
        if not isinstance(body, dict) or result.code or body.get("is_error"):
            self._raise_for_failure(result, str(body.get("result") or "") if isinstance(body, dict) else "")
        usage = body.get("usage", {})
        read, write = usage.get("cache_read_input_tokens", 0), usage.get("cache_creation_input_tokens", 0)
        counts = {
            "input": usage.get("input_tokens", 0) + read + write,
            "read": read,
            "write": write,
            "output": usage.get("output_tokens", 0),
        }
        return self._message(json.dumps(body.get("structured_output")), counts, body.get("total_cost_usd"))


class ChatCodexCli(_CliChatModel):
    @property
    def _llm_type(self) -> str:
        return "codex-cli"

    @property
    def _program(self) -> str:
        return "codex"

    @property
    def _install_hint(self) -> str:
        return "Codex CLI is not installed. Install it and log in, or choose another --model."

    async def _call(self, messages: list[BaseMessage], schema: dict[str, Any], cwd: Path) -> AIMessage:
        system, prompt = _as_text(messages)
        with tempfile.TemporaryDirectory(prefix="desk-io-") as folder:
            schema_file, answer_file = Path(folder, "schema.json"), Path(folder, "answer.json")
            schema_file.write_text(json.dumps(schema))
            argv = [
                "codex", "exec",
                "-m", self.model,
                "-c", 'model_reasoning_effort="low"',
                "-c", 'web_search="disabled"',
                "-c", "project_doc_max_bytes=0",
                "-s", "read-only",
                "--skip-git-repo-check",
                "--ephemeral",
                "--ignore-user-config",
                "--ignore-rules",
                *(arg for feature in _DISABLED_CODEX_FEATURES for arg in ("--disable", feature)),
                "--output-schema", str(schema_file),
                "-o", str(answer_file),
                "--json", "-",
            ]  # fmt: skip
            stdin = f"{system}\n\n{prompt}"
            result = await run_process(argv, stdin, cwd, self.timeout_s, drop_env=("OPENAI_API_KEY",))
            if result.code or not answer_file.exists():
                self._raise_for_failure(result, "")
            answer = answer_file.read_text()
        usage = _last_codex_usage(result.stdout)
        counts = {
            "input": usage.get("input_tokens", 0),
            "read": usage.get("cached_input_tokens", 0),
            "write": 0,
            "output": usage.get("output_tokens", 0),
        }
        return self._message(answer, counts, None)


def _last_codex_usage(stdout: str) -> dict[str, int]:
    events = [_parse_json(line) for line in stdout.splitlines() if '"usage"' in line]
    usages = [e["usage"] for e in events if isinstance(e, dict) and isinstance(e.get("usage"), dict)]
    return usages[-1] if usages else {}


def _as_text(messages: list[BaseMessage]) -> tuple[str, str]:
    """A CLI takes one text. The first and last messages are ours, those between are the conversation."""
    system = "\n\n".join(m.text for m in messages if isinstance(m, SystemMessage))
    rest = [m for m in messages if not isinstance(m, SystemMessage)]
    lines = []
    for index, message in enumerate(rest):
        middle = 0 < index < len(rest) - 1
        speaker = ("Buyer: " if isinstance(message, AIMessage) else "Supplier: ") if middle else ""
        lines.append(speaker + message.text)
    return system, "\n\n".join(lines)
