import asyncio

import pytest

from negotiation_desk.domain.models import NegotiatorAction, OutboundMessage, Terms
from negotiation_desk.suppliers.gateway import OrderRequest
from negotiation_desk.suppliers.simulator import SupplierSimulator
from negotiation_desk.suppliers.wording import TemplateWording


def message(price=90_000, round_=1, supplier="nordic", kind="offer", text="Our offer.") -> OutboundMessage:
    terms = Terms(unit_price=price, delivery_days=15, warranty_months=24, payment_days=30)
    action = NegotiatorAction(kind=kind, message=text, terms=terms if kind == "offer" else None)
    return OutboundMessage(
        message_id=f"run1:{supplier}:{round_}",
        run_id="run1",
        supplier_id=supplier,
        round=round_,
        action=action,
    )


@pytest.fixture
def profiles(profile):
    return [
        profile.model_copy(update={"id": i, "name": i.title()})
        for i in ("nordic", "atlas", "vertex", "orion")
    ]


@pytest.fixture
def sim(tmp_path, profiles):
    return SupplierSimulator(tmp_path / "s.sqlite", profiles, TemplateWording())


@pytest.fixture
def brief(request_):
    return request_.public_brief()


async def test_quote_is_the_opening_offer_and_mentions_its_price(sim, brief):
    reply = await sim.request_quote("run1", "nordic", brief)
    assert reply.terms.unit_price == 100_800
    assert "1,008" in reply.text


async def test_same_message_id_returns_first_reply_and_does_not_concede_twice(sim, brief):
    await sim.request_quote("run1", "nordic", brief)
    first = await sim.send(message())
    again = await sim.send(message(price=95_000))
    following = await sim.send(message(round_=2))
    assert again == first
    assert first.terms.unit_price == 97_300
    assert following.terms.unit_price == 93_300


async def test_state_survives_a_new_simulator_on_the_same_file(tmp_path, profiles, brief):
    path = tmp_path / "s.sqlite"
    first = SupplierSimulator(path, profiles, TemplateWording())
    await first.request_quote("run1", "nordic", brief)
    reply = await first.send(message())
    second = SupplierSimulator(path, profiles, TemplateWording())
    assert await second.send(message()) == reply
    assert (await second.send(message(round_=2))).terms.unit_price == 93_300


async def test_question_on_payment_reveals_the_payment_fact(sim, brief):
    await sim.request_quote("run1", "nordic", brief)
    reply = await sim.send(message(kind="ask", text="Would paying sooner help you?"))
    assert reply.status == "answer"
    assert "Cash flow is tight" in reply.text


async def test_order_for_standing_terms_is_confirmed(sim, brief):
    quote = await sim.request_quote("run1", "nordic", brief)
    order = OrderRequest(run_id="run1", supplier_id="nordic", terms=quote.terms, quantity=200)
    assert (await sim.place_order(order)).terms == quote.terms


async def test_second_order_for_a_run_returns_the_first_confirmation(sim, brief):
    nordic = await sim.request_quote("run1", "nordic", brief)
    atlas = await sim.request_quote("run1", "atlas", brief)
    first = await sim.place_order(
        OrderRequest(run_id="run1", supplier_id="nordic", terms=nordic.terms, quantity=200)
    )
    second = await sim.place_order(
        OrderRequest(run_id="run1", supplier_id="atlas", terms=atlas.terms, quantity=200)
    )
    assert second == first
    assert second.supplier_id == "nordic"


async def test_order_with_terms_never_agreed_is_refused(sim, brief):
    quote = await sim.request_quote("run1", "nordic", brief)
    cheaper = quote.terms.model_copy(update={"unit_price": 1})
    with pytest.raises(ValueError, match="never agreed"):
        await sim.place_order(OrderRequest(run_id="run1", supplier_id="nordic", terms=cheaper, quantity=200))


async def test_message_before_a_quote_is_refused(sim):
    with pytest.raises(ValueError, match="no quote"):
        await sim.send(message())


async def test_parallel_sends_to_four_suppliers_all_succeed(sim, brief):
    ids = sim.supplier_ids()
    await asyncio.gather(*(sim.request_quote("run1", i, brief) for i in ids))
    replies = await asyncio.gather(*(sim.send(message(supplier=i)) for i in ids))
    assert [r.status for r in replies] == ["counter"] * 4


async def test_concurrent_duplicates_concede_once(sim, brief):
    await sim.request_quote("run1", "nordic", brief)
    replies = await asyncio.gather(*(sim.send(message()) for _ in range(5)))
    assert len({r.model_dump_json() for r in replies}) == 1
    assert (await sim.send(message(round_=2))).terms.unit_price == 93_300


async def test_an_earlier_offer_can_still_be_ordered(sim, brief):
    quote = await sim.request_quote("run1", "nordic", brief)
    counter = await sim.send(message())
    assert counter.terms != quote.terms
    order = OrderRequest(run_id="run1", supplier_id="nordic", terms=quote.terms, quantity=200)
    assert (await sim.place_order(order)).terms == quote.terms
