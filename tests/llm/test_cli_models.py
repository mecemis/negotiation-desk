import json
import os
import time

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from negotiation_desk.llm.cli_models import ChatClaudeCli, ChatCodexCli
from negotiation_desk.llm.errors import ModelSetupError, QuotaExhausted
from negotiation_desk.llm.schema import strict_schema


class Terms(BaseModel):
    price: float


class Answer(BaseModel):
    text: str
    terms: Terms | None = None


SCHEMA = strict_schema(Answer)
MESSAGES = [
    SystemMessage("Be brief."),
    HumanMessage("The brief."),
    AIMessage("We offer 900."),
    HumanMessage("Too low."),
    HumanMessage("Your turn."),
]
CLAUDE_OK = json.dumps(
    {
        "is_error": False,
        "structured_output": {"text": "hi", "terms": None},
        "total_cost_usd": 0.0005,
        "usage": {
            "input_tokens": 2,
            "cache_creation_input_tokens": 800,
            "cache_read_input_tokens": 1024,
            "output_tokens": 60,
        },
    }
)
CODEX_EVENTS = json.dumps(
    {
        "type": "turn.completed",
        "usage": {"input_tokens": 1300, "cached_input_tokens": 300, "output_tokens": 85},
    }
)


async def ask(model):
    return await model.with_structured_output(SCHEMA, include_raw=True).ainvoke(MESSAGES)


def test_strict_schema_is_self_contained():
    text = json.dumps(SCHEMA)
    assert "$ref" not in text
    assert "$defs" not in text
    assert "$schema" not in text
    assert "default" not in text
    assert SCHEMA["required"] == ["text", "terms"]
    assert SCHEMA["additionalProperties"] is False


async def test_claude_cli_parses_structured_output_and_usage(fake_bin):
    fake_bin("claude", CLAUDE_OK)
    result = await ask(ChatClaudeCli(model="claude-haiku-5-5"))
    assert result["parsed"] == {"text": "hi", "terms": None}
    raw = result["raw"]
    assert raw.usage_metadata["input_tokens"] == 1826
    assert raw.usage_metadata["input_token_details"] == {"cache_read": 1024, "cache_creation": 800}
    assert raw.response_metadata["total_cost_usd"] == 0.0005


async def test_codex_cli_reads_the_output_file(fake_bin):
    fake_bin("codex", CODEX_EVENTS, last_message='{"text": "hi", "terms": null}')
    result = await ask(ChatCodexCli(model="gpt-6-luna"))
    assert result["parsed"] == {"text": "hi", "terms": None}
    assert result["raw"].usage_metadata["input_tokens"] == 1300
    assert result["raw"].usage_metadata["input_token_details"]["cache_read"] == 300


async def test_claude_prompt_goes_through_stdin_and_tools_are_off(fake_bin, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    call = fake_bin("claude", CLAUDE_OK)
    await ask(ChatClaudeCli(model="claude-haiku-5-5"))
    seen = call()
    assert seen["stdin"] == "The brief.\n\nBuyer: We offer 900.\n\nSupplier: Too low.\n\nYour turn."
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--system-prompt") + 1] == "Be brief."
    assert "--safe-mode" in argv
    assert not any("The brief" in a for a in argv)
    assert seen["cwd"] == []
    assert "ANTHROPIC_API_KEY" not in seen["env"], "the CLI must use its own login, not bill a key"


async def test_codex_runs_read_only_without_a_shell(fake_bin):
    call = fake_bin("codex", CODEX_EVENTS, last_message='{"text": "hi", "terms": null}')
    await ask(ChatCodexCli(model="gpt-6-luna"))
    argv = call()["argv"]
    assert argv[argv.index("-s") + 1] == "read-only"
    disabled = {argv[i + 1] for i, a in enumerate(argv) if a == "--disable"}
    assert {"shell_tool", "unified_exec", "apps", "plugins"} <= disabled
    assert call()["stdin"].startswith("Be brief.\n\nThe brief.")


async def test_cli_timeout_kills_the_process_group(fake_bin):
    call = fake_bin("claude", CLAUDE_OK, sleep=30)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        await ask(ChatClaudeCli(model="m", timeout_s=1))
    assert time.monotonic() - started < 5
    with pytest.raises(ProcessLookupError):
        os.kill(call()["pid"], 0)


@pytest.mark.parametrize(
    ("name", "model"), [("claude", ChatClaudeCli(model="m")), ("codex", ChatCodexCli(model="m"))]
)
async def test_usage_limit_message_becomes_quota_exhausted(fake_bin, name, model):
    message = json.dumps({"is_error": True, "result": "You've hit your usage limit. Resets 5pm"})
    fake_bin(name, message, code=1)
    with pytest.raises(QuotaExhausted, match="Resets 5pm"):
        await ask(model)


async def test_missing_login_names_the_fix(fake_bin):
    fake_bin("claude", json.dumps({"is_error": True, "result": "Not logged in. Please run /login"}), code=1)
    with pytest.raises(ModelSetupError, match="log in"):
        await ask(ChatClaudeCli(model="m"))


async def test_missing_binary_names_the_fix(monkeypatch):
    monkeypatch.setenv("PATH", "/nowhere")
    with pytest.raises(ModelSetupError, match="Claude Code"):
        await ask(ChatClaudeCli(model="m"))


@pytest.mark.parametrize(
    "message",
    [
        "You've hit your limit · resets 5pm",
        "You've hit your monthly spend limit",
        "You're out of extra usage · resets 5pm",
        "You're out of usage credits",
        "5-hour limit reached",
        "Claude AI usage limit reached|1766505600",
    ],
)
async def test_every_wording_of_a_used_up_quota_is_recognised(fake_bin, message):
    fake_bin("claude", json.dumps({"is_error": True, "result": message}), code=1)
    with pytest.raises(QuotaExhausted):
        await ask(ChatClaudeCli(model="m"))


async def test_quota_message_on_stdout_is_found_next_to_noise_on_stderr(fake_bin):
    event = json.dumps({"type": "error", "message": "You've hit your usage limit."})
    fake_bin("codex", event, code=1, stderr="Reading prompt from stdin...")
    with pytest.raises(QuotaExhausted, match="usage limit"):
        await ask(ChatCodexCli(model="m"))
