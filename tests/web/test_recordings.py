import json

import pytest

from negotiation_desk import runs
from negotiation_desk.agents.llm_agent import InformedDraft
from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.web.recordings import PLANS, AlreadyRecorded, Failed, Plan, record
from negotiation_desk.web.server import STATIC
from tests.fakes import FakeLlm
from tests.web.conftest import DRAFT

ROOMY = DRAFT.model_copy(update={"budget_text": "240,000 EUR"})
ASK = InformedDraft(kind="ask", message="Is delivery flexible?", terms=None, claims=[], sources=[])
FINE = InjectionVerdict(suspicious=False, reason="")
PLAN = Plan(name="once", title="Rejected once", about="About.", text="200 laptops", rejection="Too expensive")


def llm(**changes):
    return FakeLlm(**({"intake": ROOMY, "negotiator": ASK, "injection": FINE} | changes))


async def test_a_recording_is_the_event_log_of_a_real_run(tmp_path, use):
    use(llm())
    await record(PLAN, "ollama", tmp_path / "out", max_calls=200)
    events = json.loads((tmp_path / "out" / "once.json").read_text())["events"]
    kinds = [e["type"] for e in events]
    assert kinds[0] == "started"
    assert kinds[-1] == "finished"
    assert [e["approved"] for e in events if e["type"] == "decision"] == [False, True]
    entry = json.loads((tmp_path / "out" / "index.json").read_text())[0]
    assert entry["name"] == "once"
    assert entry["title"] == "Rejected once"
    assert entry["recorded"]


async def test_a_finished_recording_is_never_replaced(tmp_path, use):
    use(llm())
    await record(PLAN, "ollama", tmp_path / "out", max_calls=200)
    with pytest.raises(AlreadyRecorded):
        await record(PLAN, "ollama", tmp_path / "out", max_calls=200)


async def test_the_call_limit_holds_and_nothing_is_published(tmp_path, use):
    model = use(llm())
    with pytest.raises(Failed):
        await record(PLAN, "ollama", tmp_path / "out", max_calls=5)
    assert len(model.calls) == 5
    assert not (tmp_path / "out" / "once.json").exists()


async def test_a_recording_cut_short_goes_on_where_it_stopped(tmp_path, use):
    model = use(llm())
    with pytest.raises(Failed):
        await record(PLAN, "ollama", tmp_path / "out", max_calls=9)
    await record(PLAN, "ollama", tmp_path / "out", max_calls=200)
    assert len(model.texts("intake")) == 1
    events = json.loads((tmp_path / "out" / "once.json").read_text())["events"]
    assert not {"stopped", "resumed"} & {e["type"] for e in events}
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    assert [e["approved"] for e in events if e["type"] == "decision"] == [False, True]


async def test_every_recording_starts_with_a_fresh_memory(tmp_path, use):
    use(llm())
    for name in ("a", "b"):
        await record(PLAN.model_copy(update={"name": name}), "ollama", tmp_path / "out", max_calls=200)
    notes = [
        next(
            e
            for e in json.loads((tmp_path / "out" / f"{n}.json").read_text())["events"]
            if e["type"] == "notes"
        )
        for n in ("a", "b")
    ]
    assert notes[0]["notes"] == notes[1]["notes"]
    assert not (runs.HOME / "events").exists(), "it leaves the desk of the person who records alone"


def test_the_published_recordings_are_complete():
    index = json.loads((STATIC / "recordings" / "index.json").read_text())
    assert [e["name"] for e in index] == [p.name for p in PLANS]
    for entry in index:
        events = json.loads((STATIC / "recordings" / f"{entry['name']}.json").read_text())["events"]
        assert events[-1]["type"] == "finished"
        assert events[0]["model"].startswith("claude-cli:")
