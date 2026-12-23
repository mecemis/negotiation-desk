import pytest
from langchain_ollama import ChatOllama

from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.llm.cli_models import ChatClaudeCli, ChatCodexCli
from negotiation_desk.llm.errors import ModelSetupError
from negotiation_desk.llm.factory import DEFAULT_MODEL, create_model, normalise
from negotiation_desk.llm.schema import strict_schema


def test_model_spec_splits_on_the_first_colon():
    model = create_model("ollama:qwen2.5:7b")
    assert isinstance(model, ChatOllama)
    assert model.model == "qwen2.5:7b"


def test_default_needs_no_api_key():
    model = create_model(DEFAULT_MODEL)
    assert isinstance(model, ChatClaudeCli)
    assert model.model == "claude-haiku-5-5"


def test_provider_alone_uses_its_default_model():
    assert normalise("codex-cli") == "codex-cli:gpt-6-luna"
    assert isinstance(create_model("codex-cli"), ChatCodexCli)


@pytest.mark.parametrize("spec", ["gemini:x", "", "openai"])
def test_unusable_spec_explains_itself(spec):
    with pytest.raises(ModelSetupError):
        create_model(spec)


@pytest.mark.parametrize(
    ("spec", "key"), [("anthropic", "ANTHROPIC_API_KEY"), ("openai:gpt-x", "OPENAI_API_KEY")]
)
def test_missing_key_is_named(monkeypatch, spec, key):
    monkeypatch.delenv(key, raising=False)
    with pytest.raises(ModelSetupError, match=key):
        create_model(spec)


@pytest.mark.parametrize(
    ("module", "spec", "key"),
    [
        ("langchain_anthropic", "anthropic", "ANTHROPIC_API_KEY"),
        ("langchain_openai", "openai:gpt-x", "OPENAI_API_KEY"),
    ],
)
def test_api_models_accept_our_schema(monkeypatch, module, spec, key):
    pytest.importorskip(module)
    monkeypatch.setenv(key, "dummy")
    model = create_model(spec)
    schema = strict_schema(InjectionVerdict)
    assert model.with_structured_output(schema, method="json_schema", include_raw=True)
