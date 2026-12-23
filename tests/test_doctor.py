import pytest

from negotiation_desk import doctor


@pytest.fixture(autouse=True)
def no_real_ollama(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")


async def test_reports_every_provider_without_running_a_model(monkeypatch):
    monkeypatch.setenv("PATH", "/nowhere")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    checks = {c.provider: c for c in await doctor.run_checks()}
    assert set(checks) == {"claude-cli", "codex-cli", "ollama", "memory", "anthropic", "openai"}
    assert not any(c.ready for c in checks.values())
    assert "not installed" in checks["claude-cli"].detail
    assert "not running" in checks["ollama"].detail
    assert "ANTHROPIC_API_KEY" in checks["anthropic"].detail
    assert "searched by words" in checks["memory"].detail


async def test_logged_in_cli_is_ready(tmp_path, monkeypatch):
    for name in ("claude", "codex"):
        script = tmp_path / name
        script.write_text('#!/bin/sh\n[ "$2" = status ] && exit 0\nexit 3\n')
        script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    checks = {c.provider: c for c in await doctor.run_checks()}
    assert checks["claude-cli"].ready
    assert checks["codex-cli"].ready


async def test_logged_out_cli_names_the_fix(tmp_path, monkeypatch):
    script = tmp_path / "claude"
    script.write_text("#!/bin/sh\nexit 1\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    checks = {c.provider: c for c in await doctor.run_checks()}
    assert not checks["claude-cli"].ready
    assert "log in" in checks["claude-cli"].detail
