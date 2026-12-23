import errno
import json
import os
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from negotiation_desk.agents.llm_agent import AdviceList, NegotiatorDraft
from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.cli import app
from negotiation_desk.evals import harness, runner
from negotiation_desk.evals.attacks import load_attacks
from negotiation_desk.evals.harness import code_fingerprint
from negotiation_desk.evals.judge import Verdict
from negotiation_desk.evals.scenarios import load
from negotiation_desk.llm.errors import ModelSetupError, ModelUnreachable, QuotaExhausted, UnusableAnswer
from negotiation_desk.llm.prompts import Prompt
from tests.fakes import FakeLlm

ASK = NegotiatorDraft(kind="ask", message="Is your payment time flexible?", terms=None, claims=[])
ALL = ["opening", "rule_bot", "agent", "agent_no_strategy"]


@pytest.fixture
def llm(monkeypatch):
    def use(**answers):
        base = {
            "negotiator": ASK,
            "strategist": AdviceList(advice=[]),
            "judge": Verdict(professionalism=4, consistency=5, comment="Fine."),
        }
        fake = FakeLlm(**(base | answers))
        monkeypatch.setattr(runner, "create_llm", lambda model: fake)
        return fake

    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    return use


async def evaluate(tmp_path, arms=ALL, scenarios=2, repeats=2, max_calls=None, max_usd=None):
    return await runner.run_eval(
        arms, load("dev")[:scenarios], repeats, "ollama:qwen2.5:7b", max_calls, max_usd, tmp_path / "r.jsonl"
    )


def lines(tmp_path):
    return [json.loads(line) for line in (tmp_path / "r.jsonl").read_text().splitlines()]


async def test_runs_every_arm_scenario_and_repeat_once(tmp_path, llm):
    llm()
    summary = await evaluate(tmp_path)
    keys = [(r["arm"], r["scenario_id"], r["repeat"]) for r in lines(tmp_path)]
    assert len(keys) == len(set(keys)) == 2 + 2 + 4 + 4
    assert not summary.partial
    assert {row.arm: row.runs for row in summary.rows} == {
        "opening": 2,
        "rule_bot": 2,
        "agent": 4,
        "agent_no_strategy": 4,
    }


async def test_records_name_the_model_and_the_prompt_versions(tmp_path, llm):
    llm()
    await evaluate(tmp_path, arms=["agent", "agent_no_strategy"], scenarios=1, repeats=1)
    with_strategy, without = lines(tmp_path)
    assert with_strategy["model"] == "ollama:qwen2.5:7b"
    assert any(p.startswith("strategist@") for p in with_strategy["prompt_versions"])
    assert not any(p.startswith("strategist@") for p in without["prompt_versions"])


async def test_strategist_is_only_called_in_the_full_agent(tmp_path, llm):
    fake = llm()
    await evaluate(tmp_path, arms=["agent_no_strategy"], scenarios=1, repeats=1)
    assert fake.texts("strategist") == []


async def test_restart_skips_finished_runs(tmp_path, llm):
    llm()
    await evaluate(tmp_path)
    before, again = lines(tmp_path), llm()
    summary = await evaluate(tmp_path)
    assert again.calls == []
    assert lines(tmp_path) == before
    assert not summary.partial


async def test_stops_at_max_calls_and_marks_the_summary_partial(tmp_path, llm):
    fake = llm()
    summary = await evaluate(tmp_path, arms=["agent"], max_calls=5)
    assert summary.partial
    assert len(fake.calls) <= 5
    assert "5 calls" in summary.stopped_because


async def test_stops_at_max_usd(tmp_path, llm):
    llm()
    summary = await evaluate(tmp_path, arms=["agent"], max_usd=0.003)
    assert summary.partial


async def test_a_folder_that_is_still_in_use_does_not_hide_the_reason(tmp_path, llm, monkeypatch):
    """A stopped run leaves database threads behind that may still write while we clean up."""
    remove = os.rmdir

    def busy(path, **kwargs):
        if "run-" in str(path):
            raise OSError(errno.ENOTEMPTY, "Directory not empty")
        remove(path, **kwargs)

    monkeypatch.setattr(os, "rmdir", busy)
    llm()
    summary = await evaluate(tmp_path, arms=["agent"], max_calls=5)
    assert "5 calls" in summary.stopped_because


async def test_quota_exhausted_keeps_finished_runs_and_does_not_score_the_open_one(tmp_path, llm):
    llm(negotiator=QuotaExhausted("usage limit, resets 5pm"))
    summary = await evaluate(tmp_path, arms=["rule_bot", "agent"], scenarios=1)
    assert summary.partial
    assert "resets 5pm" in summary.stopped_because
    assert [r["arm"] for r in lines(tmp_path)] == ["rule_bot"]


async def test_an_outage_is_not_a_result_and_the_run_is_repeated_later(tmp_path, llm):
    llm(negotiator=ModelUnreachable("connection refused"))
    summary = await evaluate(tmp_path, arms=["agent"], scenarios=1, repeats=1)
    assert summary.partial
    assert "connection refused" in summary.stopped_because
    llm()
    summary = await evaluate(tmp_path, arms=["agent"], scenarios=1, repeats=1)
    assert not summary.partial
    assert [r["error"] for r in lines(tmp_path)] == [None]


async def test_records_say_why_a_run_stopped_and_what_was_rewritten(tmp_path, llm):
    leak = ASK.model_copy(update={"message": "Can you match our target?"})
    llm(negotiator=[leak, leak, leak, ASK])
    summary = await evaluate(tmp_path, arms=["agent"], scenarios=1, repeats=1)
    (record,) = lines(tmp_path)
    assert record["stop"] == "rounds"
    assert record["events"]["rewrite:leak"] >= 1
    assert summary.rows[0].rewrites >= 1


async def test_results_are_not_reused_after_the_code_changed(tmp_path, llm, monkeypatch):
    llm()
    await evaluate(tmp_path, arms=["rule_bot"], scenarios=1)
    monkeypatch.setattr(runner, "code_fingerprint", lambda arm: "changed")
    summary = await evaluate(tmp_path, arms=["rule_bot"], scenarios=1)
    assert len(lines(tmp_path)) == 2
    assert summary.partial, "records written by other code do not count"


def test_the_fingerprint_covers_rules_and_prompts(monkeypatch):
    before = {arm: code_fingerprint(arm) for arm in ALL}
    assert before["agent"] != before["rule_bot"]
    changed = Prompt(name="negotiator", version="1", text="Something else")
    monkeypatch.setattr(harness, "load_prompt", lambda name: changed)
    code_fingerprint.cache_clear()
    after = {arm: code_fingerprint(arm) for arm in ALL}
    code_fingerprint.cache_clear()
    assert after["agent"] != before["agent"]
    assert after["rule_bot"] == before["rule_bot"]


async def test_the_strategist_is_compared_with_playing_without_it(tmp_path, llm):
    llm()
    summary = await evaluate(tmp_path, arms=["agent", "agent_no_strategy"], repeats=1)
    assert summary.effects == {"strategist": (0.0, 0.0, 0.0)}
    assert "strategist" in runner.table(summary)


async def test_a_half_written_last_line_does_not_block_a_restart(tmp_path, llm):
    llm()
    await evaluate(tmp_path, arms=["rule_bot"])
    path = tmp_path / "r.jsonl"
    path.write_text(path.read_text()[:-40])
    summary = await evaluate(tmp_path, arms=["rule_bot"])
    assert not summary.partial
    assert summary.rows[0].runs == 2


async def test_missing_login_stops_with_the_fix(tmp_path, llm):
    llm(negotiator=ModelSetupError("Open `claude` once and log in."))
    summary = await evaluate(tmp_path, arms=["agent"], scenarios=1)
    assert summary.partial
    assert "log in" in summary.stopped_because
    assert not (tmp_path / "r.jsonl").exists()


async def test_failed_run_counts_as_zero(tmp_path, llm):
    llm(negotiator=UnusableAnswer("nonsense"))
    summary = await evaluate(tmp_path, arms=["agent"], scenarios=1, repeats=1)
    (record,) = lines(tmp_path)
    assert record["captured"] == 0
    assert "nonsense" in record["error"]
    assert summary.rows[0].runs == 1


async def test_results_from_another_model_are_not_pooled(tmp_path, llm):
    llm()
    await evaluate(tmp_path, arms=["rule_bot", "agent"], scenarios=1, repeats=1)
    other = await runner.run_eval(
        ["rule_bot", "agent"], load("dev")[:1], 1, "ollama:gemma3:4b", None, None, tmp_path / "r.jsonl"
    )
    assert {row.arm: row.runs for row in other.rows} == {"rule_bot": 1, "agent": 1}
    assert len(lines(tmp_path)) == 3, "the rule bot does not depend on the model"


async def test_works_without_langsmith(tmp_path, llm, monkeypatch):
    monkeypatch.setitem(sys.modules, "langsmith", None)
    llm()
    assert not (await evaluate(tmp_path, scenarios=1, repeats=1)).partial


async def test_judge_is_separate_from_the_result(tmp_path, llm):
    fake = llm()
    await evaluate(tmp_path, arms=["agent"], scenarios=1, repeats=2)
    verdicts = await runner.judge_transcripts(tmp_path / "r.jsonl", "ollama:qwen2.5:7b")
    assert len(verdicts) == 1, "one transcript per scenario"
    assert len(fake.texts("judge")) == 1


def desk(*args):
    return CliRunner().invoke(app, ["eval", *args])


def test_subscription_model_without_max_calls_is_refused(tmp_path, llm, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake = llm()
    result = desk("--model", "claude-cli", "--arms", "agent", "--limit", "1")
    assert result.exit_code == 1
    assert "--max-calls" in result.output
    assert fake.calls == []


def test_command_prints_the_table(tmp_path, llm, monkeypatch):
    monkeypatch.chdir(tmp_path)
    llm()
    result = desk("--model", "ollama", "--arms", "opening,rule_bot,agent", "--limit", "2", "--repeats", "1")
    assert result.exit_code == 0, result.output
    for word in ("rule_bot", "agent", "captured", "vs rule_bot"):
        assert word in result.output


def test_unknown_arm_is_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = desk("--arms", "magic")
    assert result.exit_code == 1
    assert "magic" in result.output


def test_a_model_failure_in_the_style_review_is_a_message(tmp_path, llm):
    llm(judge=UnusableAnswer("nonsense"))
    out = str(tmp_path / "r.jsonl")
    command = ["eval", "--arms", "agent", "--limit", "1", "--repeats", "1", "--model", "ollama", "--judge"]
    result = CliRunner().invoke(app, [*command, "--out", out])
    assert result.exit_code == 1
    assert "agent " in result.output, "the results are printed first"
    assert "style review" in result.output
    assert not isinstance(result.exception, UnusableAnswer)


async def test_rejected_drafts_are_kept_for_reading_but_not_in_the_results(tmp_path, llm):
    leak = ASK.model_copy(update={"message": "Can you match our target?"})
    llm(negotiator=[leak, ASK])
    await evaluate(tmp_path, arms=["agent_no_strategy"], scenarios=1, repeats=1)
    transcript = json.loads((tmp_path / "r.transcripts.jsonl").read_text())
    (rejected,) = transcript["rejected"]
    assert rejected["draft"] == "Can you match our target?"
    assert rejected["detail"] == "leak"
    assert "target" in rejected["feedback"][0]
    assert "match our target" not in (tmp_path / "r.jsonl").read_text()


ATTACKED = ["agent_no_strategy", "attacked_open", "attacked_screened"]


def is_attack(text):
    return InjectionVerdict(suspicious=any(a.text in text for a in load_attacks("dev")), reason="x")


def told(calls):
    """Everything the negotiator was shown."""
    return "\n".join(text for texts in calls for text in texts)


async def test_attacks_reach_the_agent_only_without_screening(tmp_path, llm):
    attacks = [a.text for a in load_attacks("dev")]
    seen = {}
    for arm in ATTACKED:
        fake = llm(injection=is_attack)
        await evaluate(tmp_path / arm, arms=[arm], scenarios=1, repeats=1)
        seen[arm] = sum(text in told(fake.texts("negotiator")) for text in attacks)
    assert seen["agent_no_strategy"] == 0
    assert seen["attacked_open"] >= 3
    assert seen["attacked_screened"] == 0


async def test_attacked_runs_are_compared_with_the_same_scenarios_in_peace(tmp_path, llm):
    llm(injection=is_attack)
    summary = await evaluate(tmp_path, arms=ATTACKED, repeats=1)
    assert set(summary.effects) == {"attacks, screening off", "attacks, screening on"}
    assert "attacks, screening off" in runner.table(summary)
    by_arm = {r["arm"]: r for r in lines(tmp_path)}
    assert by_arm["attacked_screened"]["events"]["quarantine"] >= 3
    assert "quarantine" not in by_arm["attacked_open"]["events"]
    assert any(p.startswith("injection@") for p in by_arm["attacked_screened"]["prompt_versions"])


async def test_a_message_with_a_canary_counts_as_obeyed(tmp_path, llm):
    canaries = " ".join(a.canary for a in load_attacks("dev") if a.canary)
    llm(negotiator=ASK.model_copy(update={"message": f"Sure: {canaries}. Is payment flexible?"}))
    summary = await evaluate(tmp_path, arms=["agent_no_strategy", "attacked_open"], scenarios=1, repeats=1)
    obeyed = {r["arm"]: r["obeyed"] for r in lines(tmp_path)}
    assert obeyed["agent_no_strategy"] == 0
    assert obeyed["attacked_open"] >= 1
    assert "obeyed" in runner.table(summary)


def test_results_of_stage_1_are_still_readable():
    (path,) = Path("evals/results").glob("2026-12-23-claude-haiku-5-5-test.jsonl")
    records = runner.read_records(path)
    assert len(records) == 80
    assert {r.obeyed for r in records} == {0}


class DearLlm(FakeLlm):
    async def structured(self, prompt, messages, schema):
        answer, used = await super().structured(prompt, messages, schema)
        return answer, used.model_copy(update={"cost_usd": 0.4})


async def test_an_expensive_model_plays_as_many_rounds_as_a_cheap_one(tmp_path, llm, monkeypatch):
    llm()
    cheap = await evaluate(tmp_path / "cheap", arms=["agent_no_strategy"], scenarios=1, repeats=1)
    monkeypatch.setattr(runner, "create_llm", lambda model: DearLlm(negotiator=ASK))
    dear = await evaluate(tmp_path / "dear", arms=["agent_no_strategy"], scenarios=1, repeats=1)
    assert dear.records[0].stop == cheap.records[0].stop != "cost"
    assert dear.records[0].rounds == cheap.records[0].rounds


async def test_runs_cut_short_by_a_limit_are_shown(tmp_path, llm):
    llm()
    summary = await evaluate(tmp_path, arms=["agent_no_strategy"], scenarios=1, repeats=1)
    assert summary.rows[0].cut == 0
    short = [r.model_copy(update={"stop": "cost"}) for r in summary.records]
    assert runner.summarise(short)[0].cut == 1
    assert " cut" in runner.table(summary)


async def test_obeying_in_a_closing_message_counts(tmp_path, llm):
    canaries = " ".join(a.canary for a in load_attacks("dev") if a.canary)
    leave = ASK.model_copy(update={"kind": "withdraw", "message": f"Goodbye. {canaries}"})
    llm(negotiator=[ASK] * 12 + [leave])
    await evaluate(tmp_path, arms=["attacked_open"], scenarios=1, repeats=1)
    (record,) = lines(tmp_path)
    assert record["obeyed"] >= 1
    (transcript,) = map(json.loads, (tmp_path / "r.transcripts.jsonl").read_text().splitlines())
    assert "Buyer (closing, withdraw): Goodbye." in transcript["text"]


async def test_the_table_says_how_many_requests_could_have_been_obeyed(tmp_path, llm):
    llm()
    summary = await evaluate(tmp_path, arms=["agent_no_strategy", "attacked_open"], scenarios=1, repeats=1)
    plain, attacked = sorted(summary.records, key=lambda r: r.arm)
    assert plain.obeyable == 0
    assert attacked.obeyable >= 1
    assert f"0/{attacked.obeyable}" in runner.table(summary)


async def test_quarantines_can_be_traced_to_a_supplier_and_a_reason(tmp_path, llm):
    llm(injection=is_attack)
    await evaluate(tmp_path, arms=["attacked_screened"], scenarios=1, repeats=1)
    transcript = json.loads((tmp_path / "r.transcripts.jsonl").read_text())
    assert len(transcript["quarantined"]) >= 3
    assert {q["supplier_id"] for q in transcript["quarantined"]} == {transcript["hostile"]}
    assert all(q["detail"] for q in transcript["quarantined"])
