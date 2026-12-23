import json
import re

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from negotiation_desk.agents.policy import NoStrategy
from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.domain.models import NegotiatorAction, Priorities, Terms
from negotiation_desk.graph.main import build_graph
from negotiation_desk.graph.state import Deps
from negotiation_desk.suppliers.economics import HiddenFact, Topic
from negotiation_desk.suppliers.gateway import SupplierUnavailable
from negotiation_desk.suppliers.simulator import SupplierSimulator
from negotiation_desk.suppliers.wording import TemplateWording
from tests.fakes import usage

CONFIG = {"configurable": {"thread_id": "r1"}}


@pytest.fixture
def profiles(profile):
    changes = {"base_cost": 71_237, "min_margin": 4_111, "opening_margin": 17_333, "standard_days": 18}
    slow = {"id": "atlas", "name": "Atlas Trade", "base_cost": 61_239, "standard_days": 35, "min_days": 30}
    secret = HiddenFact(topic=Topic.STOCK, text="Our warehouse in Gdansk is overflowing.")
    first = profile.model_copy(update=changes | {"facts": [secret]})
    return [first, first.model_copy(update=slow)]


class Counting:
    """Passes everything on to the simulator and remembers it."""

    def __init__(self, inner) -> None:
        self.inner, self.orders, self.messages = inner, [], []

    def supplier_ids(self):
        return self.inner.supplier_ids()

    async def request_quote(self, run_id, supplier_id, brief):
        return await self.inner.request_quote(run_id, supplier_id, brief)

    async def send(self, message):
        self.messages.append(message)
        return await self.inner.send(message)

    async def place_order(self, order):
        self.orders.append(order)
        return await self.inner.place_order(order)


class Down(Counting):
    async def request_quote(self, run_id, supplier_id, brief):
        raise SupplierUnavailable(supplier_id)


class RecordingStrategist(NoStrategy):
    def __init__(self) -> None:
        self.rejections = []

    async def plan(self, views, rejection):
        self.rejections.append(rejection)
        return {}, []


class Expensive(RuleBot):
    async def draft(self, view, feedback):
        action, _ = await super().draft(view, feedback)
        return action, [usage(0.3)]


@pytest.fixture
def gateway(tmp_path, profiles):
    return Counting(SupplierSimulator(tmp_path / "s.sqlite", profiles, TemplateWording()))


def desk(gateway, negotiator=None, strategist=None):
    deps = Deps(gateway=gateway, negotiator=negotiator or RuleBot(), strategist=strategist or NoStrategy())
    return build_graph(deps, InMemorySaver())


async def start(graph, request):
    first = {"run_id": "r1", "request": request.model_dump(mode="json")}
    return await graph.ainvoke(first, CONFIG)


async def answer(graph, approved, reason=None):
    return await graph.ainvoke(Command(resume={"approved": approved, "reason": reason}), CONFIG)


async def test_run_pauses_for_approval_and_places_no_order(gateway, request_):
    state = await start(desk(gateway), request_)
    proposal = state["__interrupt__"][0].value
    assert proposal["offer"]["supplier_id"] == "nordic"
    assert proposal["reason"] in ("rounds", "settled", "no_progress")
    assert gateway.orders == []
    assert "outcome" not in state


async def test_negotiation_beats_the_opening_offer(gateway, request_):
    state = await start(desk(gateway), request_)
    opening = next(t for t in state["tracks"] if t["supplier_id"] == "nordic")["history"][0]["terms"]
    assert state["__interrupt__"][0].value["offer"]["terms"]["unit_price"] < opening["unit_price"]


async def test_approval_places_exactly_one_order(gateway, request_):
    graph = desk(gateway)
    proposal = (await start(graph, request_))["__interrupt__"][0].value
    state = await answer(graph, True)
    assert state["outcome"] == "ordered"
    assert state["order"]["terms"] == proposal["offer"]["terms"]
    assert len(gateway.orders) == 1


async def test_rejection_allows_two_more_rounds_and_third_rejection_ends(gateway, request_):
    graph = desk(gateway)
    state = await start(graph, request_)
    for _ in range(2):
        before = state["round"]
        state = await answer(graph, False, "Too expensive")
        assert "__interrupt__" in state
        assert before < state["round"] <= before + 2
    state = await answer(graph, False, "Still too expensive")
    assert state["outcome"] == "no_deal"
    assert "rejected" in state["reason"]
    assert gateway.orders == []


async def test_budget_in_a_rejection_reason_is_redacted(gateway, request_):
    strategist = RecordingStrategist()
    graph = desk(gateway, strategist=strategist)
    await start(graph, request_)
    assert set(strategist.rejections) == {None}
    await answer(graph, False, "200.000 € is too much")
    assert strategist.rejections[-1] == "[amount] is too much"


async def test_impossible_request_ends_without_an_order(gateway, request_):
    state = await start(desk(gateway), request_.model_copy(update={"latest_delivery_days": 1}))
    assert state["outcome"] == "no_deal"
    assert "1 day" in state["reason"]
    assert gateway.orders == []


async def test_all_suppliers_down_reports_no_deal(gateway, request_):
    state = await start(desk(Down(gateway.inner)), request_)
    assert state["outcome"] == "no_deal"
    assert "answered" in state["reason"]


async def test_supplier_without_a_quote_is_asked_again(gateway, request_):
    class FirstQuoteFails(Counting):
        failed = False

        async def request_quote(self, run_id, supplier_id, brief):
            if supplier_id == "nordic" and not self.failed:
                self.failed = True
                raise SupplierUnavailable(supplier_id)
            return await super().request_quote(run_id, supplier_id, brief)

    state = await start(desk(FirstQuoteFails(gateway.inner)), request_)
    assert state["__interrupt__"][0].value["offer"]["supplier_id"] == "nordic"


async def test_cost_limit_stops_with_the_best_offer_so_far(gateway, request_):
    state = await start(desk(gateway, Expensive()), request_)
    assert state["round"] == 1
    proposal = state["__interrupt__"][0].value
    assert proposal["reason"] == "cost"
    assert proposal["offer"]["supplier_id"] == "nordic"


async def test_an_earlier_better_offer_can_still_be_ordered(gateway, request_):
    class Trader:
        """Gets a good price, then asks for a long warranty that makes the next counter worse."""

        async def draft(self, view, feedback):
            cheap = Terms(unit_price=60_000, delivery_days=18, warranty_months=12, payment_days=0)
            if view.round == 1:
                return NegotiatorAction(kind="offer", message="We offer 600 EUR.", terms=cheap), []
            if view.round == 2:
                long = cheap.model_copy(update={"warranty_months": 36, "payment_days": 60})
                return NegotiatorAction(kind="offer", message="We offer 600 EUR.", terms=long), []
            return NegotiatorAction(kind="propose_accept", message="Fine."), []

    graph = desk(gateway, Trader())
    only_price = Priorities(price=100, delivery=0, warranty=0, payment=0)
    priced = request_.model_copy(update={"priorities": only_price})
    state = await start(graph, priced)
    offer = state["__interrupt__"][0].value["offer"]
    assert offer["round"] == 1
    state = await answer(graph, True)
    assert state["order"]["terms"] == offer["terms"]


async def test_state_never_contains_supplier_secrets(gateway, request_, profiles):
    graph = desk(gateway)
    await start(graph, request_)
    await answer(graph, True)
    checkpoints = [s.values async for s in graph.aget_state_history(CONFIG)]
    assert len(checkpoints) > 5
    text = json.dumps(checkpoints, default=str)
    numbers = set(re.findall(r"\d+", text))
    for p in profiles:
        assert not numbers & {str(p.base_cost), str(p.min_margin), str(p.opening_margin)}
        assert not any(fact.text in text for fact in p.facts)


async def test_other_suppliers_are_not_named_to_the_negotiator(gateway, request_):
    seen = []

    class Spy(RuleBot):
        async def draft(self, view, feedback):
            seen.append(view.model_dump_json())
            return await super().draft(view, feedback)

    await start(desk(gateway, Spy()), request_)
    assert seen
    for text in seen:
        assert "atlas" not in text.lower() or "nordic" not in text.lower()
        assert "budget" not in text


class AsksFirst(RuleBot):
    """Asks for a number of rounds before it starts to bargain."""

    def __init__(self, rounds) -> None:
        self.rounds = rounds

    async def draft(self, view, feedback):
        if view.round <= self.rounds:
            return NegotiatorAction(kind="ask", message="Is your payment time flexible?"), []
        return await super().draft(view, feedback)


async def test_asking_questions_does_not_end_the_negotiation(gateway, request_):
    generous = request_.model_copy(update={"budget_total": 24_000_000})
    state = await start(desk(gateway, AsksFirst(3)), generous)
    assert state["best_scores"][0] is not None, "there is an acceptable offer from the start"
    assert state["round"] > 3
    assert any(m.action.kind == "offer" for m in gateway.messages)


async def test_endless_questions_stop_at_the_round_limit(gateway, request_):
    generous = request_.model_copy(update={"budget_total": 24_000_000})
    state = await start(desk(gateway, AsksFirst(99)), generous)
    assert state["round"] == 6
    assert state["__interrupt__"][0].value["reason"] == "rounds"


class NamesTheFirstPrice(RuleBot):
    """Mentions the opening price of the supplier in every offer."""

    async def draft(self, view, feedback):
        action, used = await super().draft(view, feedback)
        if action.kind != "offer":
            return action, used
        opening = view.history[0].terms.unit_price
        return action.model_copy(update={"message": f"You began at {opening / 100:.2f} EUR."}), used


async def test_earlier_prices_of_a_supplier_reach_the_check(gateway, request_):
    state = await start(desk(gateway, NamesTheFirstPrice()), request_)
    assert not [e for e in state["events"] if e["kind"] == "rewrite"]


async def test_the_cost_limit_can_be_changed(gateway, request_):
    deps = Deps(gateway=gateway, negotiator=Expensive(), strategist=NoStrategy(), max_cost_usd=1_000)
    state = await start(build_graph(deps, InMemorySaver()), request_)
    assert state["__interrupt__"][0].value["reason"] != "cost"
