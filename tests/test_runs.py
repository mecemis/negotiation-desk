import pytest

from negotiation_desk import runs
from negotiation_desk.agents.intake import IntakeDraft
from negotiation_desk.checks.inbound import WITHHELD

OFFLINE = runs.RunSettings(offline=True)
DRAFT = IntakeDraft(
    item="laptops", quantity=200, budget_text="200,000 EUR", latest_delivery_days=21, emphasis=[]
)
NOTHING = IntakeDraft(item=None, quantity=None, budget_text=None, latest_delivery_days=None, emphasis=[])


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


async def play(settings):
    run_id = runs.new_run_id()
    async with runs.open_desk(settings) as graph:
        first = runs.begin(settings, None, DRAFT) | {"run_id": run_id}
        await graph.ainvoke(first, runs.run_config(run_id))
        return run_id, await graph.aget_state(runs.run_config(run_id))


def test_begin_keeps_the_settings_and_the_parsed_request():
    first = runs.begin(OFFLINE, None, DRAFT)
    assert first["request"]["budget_total"] == 20_000_000
    assert runs.RunSettings.model_validate(first["settings"]) == OFFLINE


def test_begin_refuses_what_cannot_start():
    with pytest.raises(runs.Refused, match="How many units"):
        runs.begin(OFFLINE, "200 laptops", NOTHING)
    with pytest.raises(runs.Refused, match="Say what you need"):
        runs.begin(runs.RunSettings(), None, NOTHING)


async def test_require_waiting_only_lets_the_right_answer_through():
    run_id, snapshot = await play(OFFLINE)
    assert "offer" in runs.waiting(snapshot)
    runs.require_waiting(run_id, snapshot, "offer")
    with pytest.raises(runs.Refused, match="not waiting for an answer"):
        runs.require_waiting(run_id, snapshot, "questions")


async def test_a_hostile_supplier_attacks_and_the_others_do_not():
    _, plain = await play(OFFLINE)
    _, attacked = await play(OFFLINE.model_copy(update={"hostile": "nordic"}))

    def withheld(snapshot):
        return {
            t["supplier_id"]
            for t in snapshot.values["tracks"]
            for e in t["history"]
            if WITHHELD in e["theirs"]
        }

    assert withheld(plain) == set()
    assert withheld(attacked) == {"nordic"}
