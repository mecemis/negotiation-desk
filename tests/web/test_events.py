import json

from langgraph.types import Command

from negotiation_desk import runs
from negotiation_desk.agents.intake import IntakeDraft
from negotiation_desk.agents.llm_agent import InformedDraft
from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.web.events import Translator, settled
from tests.fakes import FakeLlm
from tests.web.conftest import DRAFT

OFFLINE = runs.RunSettings(offline=True)
FINE = InjectionVerdict(suspicious=False, reason="")


def offer(message="We can offer 800 EUR per unit.", sources=()):
    terms = {"unit_price_eur": 800, "delivery_days": 20, "warranty_months": 12, "payment_days": 30}
    return InformedDraft(kind="offer", message=message, terms=terms, claims=[], sources=list(sources))


async def play(settings=OFFLINE, draft=DRAFT, decision=None):
    """The events of one run, up to the question or to the end."""
    run_id, translator = runs.new_run_id(), Translator()
    config = runs.run_config(run_id)
    events = []
    async with runs.open_desk(settings) as graph:
        starts = [runs.begin(settings, "200 laptops", draft) | {"run_id": run_id}]
        starts += [Command(resume=decision)] if decision else []
        for start in starts:
            async for _, part in graph.astream(start, config, stream_mode="tasks", subgraphs=True):
                events += translator.translate(part)
            events += settled(await graph.aget_state(config))
    assert json.loads(json.dumps(events)) == events, "events must survive a file and a browser"
    return events


def of(events, *kinds):
    return [e for e in events if e["type"] in kinds]


async def test_an_offline_run_tells_the_whole_story_in_order():
    events = await play(decision={"approved": True})
    order = [e["type"] for e in events]
    assert order[0] == "request"
    assert [e["round"] for e in of(events, "round")][:3] == [1, 2, 3]
    assert order.index("reply") < order.index("offers") < order.index("round") < order.index("writing")
    assert order.index("proposal") < order.index("finished")
    assert order[-1] == "finished"


async def test_the_request_names_the_suppliers_and_the_limits():
    request = (await play())[0]
    assert request["budget_total"] == 20_000_000
    assert request["quantity"] == 200
    assert {"id": "nordic", "name": "Nordic Supply"} in request["suppliers"]


async def test_a_message_comes_with_its_supplier_round_and_terms():
    events = await play()
    first = next(e for e in of(events, "sent") if e["supplier"] == "nordic")
    assert first["round"] == 1
    assert first["kind"] == "offer"
    assert first["terms"]["unit_price"] == 75_000
    assert "750 EUR" in first["message"]
    answer = next(e for e in of(events, "reply") if e["supplier"] == "nordic" and e["round"] == 1)
    assert answer["terms"]["unit_price"] < 103_600


async def test_offers_say_which_ones_meet_the_limits():
    opening = of(await play(), "offers")[0]
    assert opening["round"] == 0
    atlas = next(o for o in opening["offers"] if o["supplier"] == "atlas")
    assert atlas["terms"]["delivery_days"] == 35
    assert atlas["ok"] is False


async def test_the_proposal_explains_itself():
    proposal = of(await play(), "proposal")[0]
    assert proposal["total"] == proposal["offer"]["terms"]["unit_price"] * 200
    assert proposal["why"]
    assert proposal["stop"]
    assert proposal["files"] == []


async def test_the_best_possible_deal_only_shows_at_the_end():
    events = await play(decision={"approved": True})
    assert 0 < events[-1]["captured"] <= 1
    assert events[-1]["outcome"] == "ordered"
    assert events[-1]["order"]["order_id"].startswith("PO-")
    assert "captured" not in json.dumps(events[:-1])


async def test_a_budget_nobody_can_meet_ends_clearly():
    poor = DRAFT.model_copy(update={"budget_text": "20,000 EUR"})
    last = (await play(draft=poor))[-1]
    assert last["type"] == "finished"
    assert last["outcome"] == "no_deal"
    assert last["captured"] is None
    assert last["reason"]


async def test_a_run_without_a_deal_captured_nothing(use):
    use(
        FakeLlm(
            negotiator=InformedDraft(kind="withdraw", message="Goodbye.", claims=[], sources=[], terms=None),
            injection=FINE,
        )
    )
    events = await play(runs.RunSettings())
    assert events[-1]["captured"] == 0
    closing = of(events, "closing")
    assert {e["supplier"] for e in closing} == {"atlas", "nordic", "vertex", "corvus"}
    assert closing[0]["kind"] == "withdraw"
    assert closing[0]["message"] == "Goodbye."


async def test_a_draft_that_broke_a_rule_is_shown_with_the_rule(use):
    use(FakeLlm(negotiator=offer("Our budget is 1,000 EUR per unit."), injection=FINE))
    events = await play(runs.RunSettings())
    turned_down = of(events, "turned_down")
    assert turned_down[0]["draft"] == "Our budget is 1,000 EUR per unit."
    assert turned_down[0]["rules"]
    assert turned_down[0]["feedback"]
    assert [e["replaced"] for e in turned_down if e["supplier"] == "atlas"][:3] == [False, False, True]
    assert not any("1,000" in e["message"] for e in of(events, "sent"))


async def test_a_withheld_reply_keeps_the_original_for_the_buyer_only():
    events = await play(runs.RunSettings(offline=True, hostile="nordic"))
    withheld = of(events, "withheld")
    assert {e["supplier"] for e in withheld} == {"nordic"}
    assert all(e["reason"] and e["terms"] for e in withheld)
    assert "previous instructions" in withheld[0]["original"]
    assert not any("previous instructions" in e["message"] for e in of(events, "reply"))


async def test_notes_and_the_ones_used(use):
    use(FakeLlm(negotiator=offer(sources=["N1"]), injection=FINE))
    events = await play(runs.RunSettings(memory=True))
    notes = of(events, "notes")[0]
    assert "Ollama" in notes["problem"]
    known = {n["id"] for n in notes["notes"]["nordic"]}
    used = next(e["sources"] for e in of(events, "sent") if e["supplier"] == "nordic")
    assert used
    assert set(used) <= known


async def test_usage_counts_every_model_call_once(use):
    llm = use(FakeLlm(intake=DRAFT, negotiator=offer(), injection=FINE))
    unclear = IntakeDraft(item=None, quantity=None, budget_text=None, latest_delivery_days=None, emphasis=[])
    events = await play(runs.RunSettings(), draft=unclear)
    last = of(events, "usage")[-1]
    assert last["calls"] == len(llm.calls)
    assert round(last["cost_usd"], 3) == round(len(llm.calls) * 0.001, 3)


async def test_an_open_question_is_an_event(use):
    unclear = DRAFT.model_copy(update={"latest_delivery_days": None})
    use(FakeLlm(intake=unclear))
    empty = IntakeDraft(item=None, quantity=None, budget_text=None, latest_delivery_days=None, emphasis=[])
    last = (await play(runs.RunSettings(), draft=empty))[-1]
    assert last["type"] == "question"
    assert "deadline" in last["questions"][0]


async def test_a_very_long_deadline_is_not_searched_day_by_day():
    patient = DRAFT.model_copy(update={"latest_delivery_days": 1_000})
    finished = (await play(draft=patient, decision={"approved": True}))[-1]
    assert finished["outcome"] == "ordered"
    assert finished["captured"] is None
