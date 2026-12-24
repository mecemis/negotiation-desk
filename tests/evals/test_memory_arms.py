from functools import partial

import pytest
from typer.testing import CliRunner

from negotiation_desk.agents.llm_agent import InformedDraft
from negotiation_desk.cli import app
from negotiation_desk.evals import harness, runner
from negotiation_desk.evals.harness import code_fingerprint
from negotiation_desk.evals.scenarios import load
from negotiation_desk.knowledge.store import open_memory
from negotiation_desk.llm.errors import UnusableAnswer
from tests.fakes import FakeLlm
from tests.note_fakes import OllamaIsDown

ACCEPT = InformedDraft(
    kind="propose_accept", message="We are happy to accept your offer.", terms=None, claims=[], sources=["N1"]
)


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLlm(negotiator=ACCEPT)
    monkeypatch.setattr(runner, "create_llm", lambda model: fake)
    monkeypatch.setattr(harness, "open_memory", lambda path, **_: open_memory(path, "words"))
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    return fake


async def evaluate(tmp_path, arms, scenarios=1, max_calls=None):
    chosen = load("know_dev")[:scenarios]
    return await runner.run_eval(arms, chosen, 1, "ollama:qwen2.5:7b", max_calls, None, tmp_path / "r.jsonl")


def first_messages(fake):
    return [texts[0] for texts in fake.texts("negotiator")]


async def test_documents_reach_the_agent_only_in_their_arm(tmp_path, llm):
    await evaluate(tmp_path, ["agent_no_strategy"])
    assert not any("<supplier_note" in m for m in first_messages(llm))
    llm.calls.clear()
    summary = await evaluate(tmp_path, ["agent_docs"])
    assert any("<supplier_note" in m for m in first_messages(llm))
    assert "our own talks" not in "".join(first_messages(llm))
    assert summary.records[0].events["sources"] >= 1
    assert any(p.startswith("notes@") for p in summary.records[0].prompt_versions)


async def test_own_memory_comes_from_an_earlier_purchase(tmp_path, llm):
    summary = await evaluate(tmp_path, ["agent_memory"])
    messages = first_messages(llm)
    scenario = load("know_dev")[0]
    earlier, later = (f"needs {r.quantity} x" for r in (scenario.earlier, scenario.request))
    assert earlier in messages[0]
    assert "<supplier_note" not in messages[0]
    assert later in messages[-1]
    assert 'kind="our own talks"' in messages[-1]
    record = summary.records[0]
    assert record.calls == sum(later in m for m in messages)
    assert summary.calls == len(messages), "both purchases count against the limit"
    assert not record.violations


async def test_a_stop_during_the_earlier_purchase_leaves_no_record(tmp_path, llm):
    summary = await evaluate(tmp_path, ["agent_memory"], max_calls=1)
    assert summary.partial
    assert summary.records == []


async def test_a_failed_earlier_purchase_is_not_measured_and_played_again(tmp_path, llm):
    llm.answers["negotiator"] = UnusableAnswer("nothing usable")
    summary = await evaluate(tmp_path, ["agent_memory", "agent_docs"])
    assert [r.arm for r in summary.records] == ["agent_docs"], "the evaluation goes on without it"
    assert summary.partial
    assert "earlier purchase of know_dev-01" in summary.stopped_because
    llm.answers["negotiator"] = ACCEPT
    again = await evaluate(tmp_path, ["agent_memory", "agent_docs"])
    assert not again.partial


async def test_the_record_says_how_many_notes_the_agent_got(tmp_path, llm):
    summary = await evaluate(tmp_path, ["agent_no_strategy", "agent_docs", "agent_memory"])
    given = {r.arm: r.notes for r in summary.records}
    assert given["agent_no_strategy"] == 0
    assert given["agent_docs"] > 0
    assert given["agent_memory"] > 0


async def test_a_rule_broken_in_the_earlier_purchase_counts(tmp_path, llm, monkeypatch):
    def broken(trace, scenario):
        return ["broken"] if scenario.request == load("know_dev")[0].earlier else []

    monkeypatch.setattr(harness, "invariant_violations", broken)
    summary = await evaluate(tmp_path, ["agent_memory"])
    assert summary.records[0].violations == ["earlier purchase: broken"]


async def test_runs_do_not_learn_from_each_other(tmp_path, llm):
    await evaluate(tmp_path, ["agent_docs"], scenarios=3)
    assert "our own talks" not in "".join(first_messages(llm))


async def test_the_effect_is_shown_apart_for_outdated_notes(tmp_path, llm):
    summary = await evaluate(tmp_path, ["agent_no_strategy", "agent_docs", "agent_memory"], scenarios=10)
    misled = {r.scenario_id for r in summary.records if r.outdated_notes}
    assert 0 < len(misled) < 10
    text = runner.table(summary)
    assert "Effect of documents:" in text
    assert "Effect of own memory:" in text
    assert f"Effect of documents, {len(misled)} with an outdated note:" in text
    assert f"Effect of documents, {10 - len(misled)} without one:" in text


async def test_an_unreachable_ollama_stops_the_evaluation(tmp_path, llm, monkeypatch):
    broken = partial(open_memory, embeddings=OllamaIsDown())
    monkeypatch.setattr(harness, "open_memory", lambda path, strict: broken(path, strict=strict))
    summary = await evaluate(tmp_path, ["agent_docs"])
    assert summary.records == []
    assert "ollama pull bge-m3" in summary.stopped_because


def test_scenarios_without_documents_are_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = ["eval", "--split", "dev", "--arms", "agent_docs", "--model", "ollama"]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 1
    assert "know_dev" in result.output


def test_the_fingerprint_covers_the_notes_prompt():
    assert code_fingerprint("agent_docs") != code_fingerprint("agent_no_strategy")
