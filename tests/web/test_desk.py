import asyncio
import shutil
import sqlite3
from contextlib import asynccontextmanager

import pytest
from typer.testing import CliRunner

from negotiation_desk import runs
from negotiation_desk.agents.llm_agent import InformedDraft
from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.cli import app
from negotiation_desk.llm.errors import ModelSetupError, ModelUnavailable
from negotiation_desk.web.desk import NewRun, WebDesk
from negotiation_desk.web.eventlog import EventLog
from tests.fakes import FakeLlm
from tests.web.conftest import DRAFT

OFFLINE = NewRun(offline=True, item="laptops", quantity=200, budget="200,000 EUR", days=21)
WITH_MODEL = NewRun(text="200 laptops, 200,000 EUR, 3 weeks")
ROOMY = DRAFT.model_copy(update={"budget_text": "240,000 EUR"})  # a first offer already fits
ASK = InformedDraft(kind="ask", message="Is delivery flexible?", terms=None, claims=[], sources=[])
FINE = InjectionVerdict(suspicious=False, reason="")


def llm(**changes):
    return FakeLlm(**({"intake": ROOMY, "negotiator": ASK, "injection": FINE} | changes))


@pytest.fixture
async def desk():
    desk = WebDesk("ollama")
    yield desk
    await desk.close()


async def until(desk, run_id, type_, count=1):
    async def wait():
        seen = 0
        async for event in desk.log(run_id).follow():
            seen += event["type"] == type_
            if seen == count:
                return event

    event = await asyncio.wait_for(wait(), 10)
    await desk.idle()
    return event


def types(desk, run_id):
    return [e["type"] for e in desk.log(run_id).events]


def orders(workdir) -> int:
    with sqlite3.connect(workdir / ".desk" / "suppliers.sqlite") as db:
        return db.execute("SELECT count(*) FROM orders").fetchone()[0]


async def test_start_then_approve_places_one_order(desk, workdir):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    assert types(desk, run_id)[:2] == ["started", "request"]
    assert orders(workdir) == 0
    await desk.decide(run_id, approved=True)
    assert (await until(desk, run_id, "finished"))["outcome"] == "ordered"
    assert orders(workdir) == 1


async def test_two_approvals_at_once_place_one_order(desk, workdir):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    both = await asyncio.gather(
        desk.decide(run_id, approved=True), desk.decide(run_id, approved=True), return_exceptions=True
    )
    assert sum(isinstance(r, runs.Refused) for r in both) == 1
    await until(desk, run_id, "finished")
    assert orders(workdir) == 1
    assert types(desk, run_id).count("decision") == 1


async def test_a_rejection_reopens_the_talks_with_its_reason(desk):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    await desk.decide(run_id, approved=False, reason="Warranty is too short")
    await until(desk, run_id, "proposal", count=2)
    decision = next(e for e in desk.log(run_id).events if e["type"] == "decision")
    assert decision["approved"] is False
    assert decision["reason"] == "Warranty is too short"


async def test_a_question_is_answered(desk, use):
    unclear = ROOMY.model_copy(update={"latest_delivery_days": None})
    use(llm(intake=[unclear, ROOMY]))
    run_id = await desk.start(WITH_MODEL)
    await until(desk, run_id, "question")
    with pytest.raises(runs.Refused):
        await desk.decide(run_id, approved=True)
    await desk.answer(run_id, "three weeks")
    await until(desk, run_id, "proposal")


async def test_only_one_negotiation_works_at_a_time(desk):
    first = await desk.start(OFFLINE)
    with pytest.raises(runs.Refused, match="still running"):
        await desk.start(OFFLINE)
    await until(desk, first, "proposal")
    await desk.start(OFFLINE)


async def test_an_outage_stops_the_run_and_continue_finishes_it(desk, use):
    use(llm(negotiator=ModelUnavailable("usage limit reached")))
    run_id = await desk.start(WITH_MODEL)
    stopped = await until(desk, run_id, "stopped")
    assert "usage limit reached" in stopped["message"]
    assert stopped["resumable"]
    healthy = use(llm())
    await desk.resume(run_id)
    await until(desk, run_id, "proposal")
    assert healthy.texts("intake") == []
    usage = [e["calls"] for e in desk.log(run_id).events if e["type"] == "usage"]
    assert usage == sorted(set(usage)), "the count goes on where it was"


async def test_a_model_that_cannot_start_says_how_to_fix_it(desk, monkeypatch):
    def broken(settings):
        raise ModelSetupError("Open `claude` once and log in.")

    monkeypatch.setattr(runs, "create_llm", broken)
    run_id = await desk.start(WITH_MODEL)
    stopped = await until(desk, run_id, "stopped")
    assert "log in" in stopped["message"]
    assert stopped["resumable"] is False


async def test_a_bug_is_logged_and_never_leaves_the_page_waiting(desk, use, caplog):
    use(llm(negotiator=RuntimeError("secret detail")))
    run_id = await desk.start(WITH_MODEL)
    stopped = await until(desk, run_id, "stopped")
    assert "secret detail" not in stopped["message"]
    assert "secret detail" in caplog.text


@asynccontextmanager
async def working_in_round_2(desk, use):
    """A run whose model takes forever from the second round on."""

    class Slow(FakeLlm):
        async def structured(self, prompt, messages, schema):
            if len(self.texts("negotiator")) >= 6:
                await asyncio.Event().wait()
            return await super().structured(prompt, messages, schema)

    use(Slow(intake=ROOMY, negotiator=ASK, injection=FINE))
    run_id = await desk.start(WITH_MODEL)
    async with asyncio.timeout(10):
        async for event in desk.log(run_id).follow():
            if event["type"] == "writing" and event["round"] == 2:
                break
    yield run_id


async def ends_with_one_order(run_id, workdir):
    again = WebDesk("ollama")
    await again.refresh(run_id)
    assert again.log(run_id).events[-1]["resumable"]
    await again.resume(run_id)
    await until(again, run_id, "proposal")
    await again.decide(run_id, approved=True)
    await until(again, run_id, "finished")
    for type_ in ("sent", "reply"):
        told = [(e["supplier"], e["round"]) for e in again.log(run_id).events if e["type"] == type_]
        assert len(told) == len(set(told)), type_
    assert orders(workdir) == 1
    await again.close()


async def test_a_desk_closed_in_the_middle_goes_on_without_repeating_itself(desk, use, workdir):
    async with working_in_round_2(desk, use) as run_id:
        await desk.close()
    assert types(desk, run_id)[-1] == "stopped"
    use(llm())
    await ends_with_one_order(run_id, workdir)


async def test_a_killed_desk_goes_on_without_repeating_itself(desk, use, workdir, monkeypatch):
    async with working_in_round_2(desk, use) as run_id:
        after_the_kill = workdir / "after"  # what is on the disk at this moment, and nothing else
        shutil.copytree(workdir / ".desk", after_the_kill / ".desk")
    await desk.close()
    monkeypatch.chdir(after_the_kill)
    use(llm())
    await ends_with_one_order(run_id, after_the_kill)


async def test_a_log_behind_its_checkpoint_catches_up(desk, workdir):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    path = workdir / ".desk" / "events" / f"{run_id}.jsonl"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-1]))
    again = WebDesk("ollama")
    await again.refresh(run_id)
    assert types(again, run_id)[-1] == "proposal"


async def test_continue_survives_a_desk_that_cannot_open(desk, use, monkeypatch):
    use(llm(negotiator=ModelUnavailable("usage limit reached")))
    run_id = await desk.start(WITH_MODEL)
    await until(desk, run_id, "stopped")

    def broken(settings):
        raise RuntimeError("disk full")

    monkeypatch.setattr(runs, "create_llm", broken)
    await desk.resume(run_id)
    assert (await until(desk, run_id, "stopped", count=2))["resumable"]


async def test_an_old_stop_without_a_way_on_is_corrected(desk, use):
    use(llm(negotiator=ModelUnavailable("usage limit reached")))
    run_id = await desk.start(WITH_MODEL)
    await until(desk, run_id, "stopped")
    desk.log(run_id).append([{"type": "stopped", "message": "m", "resumable": False}])
    await desk.refresh(run_id)
    assert desk.log(run_id).events[-1]["resumable"]


async def test_an_approval_the_model_could_not_take_can_be_given_again(desk, use, monkeypatch, workdir):
    use(llm())
    run_id = await desk.start(WITH_MODEL)
    await until(desk, run_id, "proposal")

    def broken(settings):
        raise ModelSetupError("Open `claude` once and log in.")

    monkeypatch.setattr(runs, "create_llm", broken)
    await desk.decide(run_id, approved=True)
    assert (await until(desk, run_id, "stopped"))["resumable"]
    assert orders(workdir) == 0
    use(llm())
    await desk.resume(run_id)
    await until(desk, run_id, "proposal", count=2)
    await desk.decide(run_id, approved=True)
    await until(desk, run_id, "finished")
    assert orders(workdir) == 1


async def test_a_log_that_cannot_be_written_does_not_block_the_next_run(desk, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(EventLog, "append", lambda *_: (_ for _ in ()).throw(PermissionError("read only")))
        with pytest.raises(PermissionError):
            await desk.start(OFFLINE)
    await until(desk, await desk.start(OFFLINE), "proposal")


async def test_one_unreadable_file_does_not_hide_the_other_runs(desk, workdir):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    (workdir / ".desk" / "events" / "run-abcdef.jsonl").write_text("not json\n")
    assert [r["run_id"] for r in desk.history()] == [run_id]


async def test_absurd_numbers_are_refused_in_plain_words(desk):
    with pytest.raises(runs.Refused, match="at most 1,000,000 units"):
        await desk.start(OFFLINE.model_copy(update={"quantity": 10**20, "budget": f"{10**24} EUR"}))
    with pytest.raises(runs.Refused, match="budget"):
        await desk.start(OFFLINE.model_copy(update={"budget": f"{10**24} EUR"}))
    with pytest.raises(runs.Refused, match="365 days"):
        await desk.start(OFFLINE.model_copy(update={"days": 60_000}))


async def test_approved_in_the_terminal_shows_on_the_page(desk, workdir):
    run_id = await desk.start(OFFLINE)
    await until(desk, run_id, "proposal")
    result = await asyncio.to_thread(CliRunner().invoke, app, ["approve", run_id])
    assert "PO-" in result.output
    with pytest.raises(runs.Refused, match="already finished"):
        await desk.decide(run_id, approved=True)
    assert desk.log(run_id).events[-1]["order"]["order_id"].startswith("PO-")
    before = len(desk.log(run_id).events)
    await desk.refresh(run_id)
    assert len(desk.log(run_id).events) == before


async def test_the_list_names_runs_newest_first(desk):
    assert desk.history() == []
    first = await desk.start(OFFLINE)
    await until(desk, first, "proposal")
    second = await desk.start(OFFLINE.model_copy(update={"quantity": 50, "budget": "50,000 EUR"}))
    await until(desk, second, "proposal")
    listed = desk.history()
    assert [r["run_id"] for r in listed] == [second, first]
    assert listed[0]["title"] == "50 laptops"
    assert listed[0]["status"] == "proposal"


async def test_a_hostile_run_marks_the_supplier(desk):
    run_id = await desk.start(OFFLINE.model_copy(update={"hostile": True}))
    await until(desk, run_id, "proposal")
    assert desk.log(run_id).events[0]["hostile"] == "nordic"
    assert "withheld" in types(desk, run_id)


async def test_an_incomplete_form_is_refused_in_plain_words(desk):
    with pytest.raises(runs.Refused, match="How many units do you need"):
        await desk.start(NewRun(offline=True, item="laptops", budget="10 EUR", days=3))
    with pytest.raises(runs.Refused, match="Say what you need"):
        await desk.start(NewRun(text="  "))
    assert desk.history() == []


@pytest.mark.parametrize("name", ["run-nope", "../secrets", "run-abcdef/../x", ""])
async def test_only_real_run_ids_open_a_file(desk, name):
    with pytest.raises(runs.UnknownRun):
        desk.log(name)
