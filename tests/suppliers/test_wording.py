import pytest

from negotiation_desk.domain.models import NegotiatorAction
from negotiation_desk.suppliers.economics import (
    Decision,
    HiddenFact,
    SupplierState,
    Topic,
    decide,
    opening_terms,
)
from negotiation_desk.suppliers.wording import TemplateWording

ASK = NegotiatorAction(kind="ask", message="?")


@pytest.mark.parametrize(
    ("question", "topic"),
    [
        (
            "Thank you for the offer with 12 months warranty and payment in 30 days. "
            "How flexible is your delivery?",
            Topic.DELIVERY,
        ),
        ("Payment in 30 days is fine. Would a longer warranty be expensive for you?", Topic.WARRANTY),
        ("Do you have these in stock?", Topic.STOCK),
        ("Please tell us about your payment terms.", Topic.PAYMENT),
        ("What matters most to you?", Topic.OTHER),
        (
            "How would the price change if payment were made on delivery and not 30 days after delivery?",
            Topic.PAYMENT,
        ),
        ("How much would the unit price change if we paid earlier, at 0 days instead of 30?", Topic.PAYMENT),
        ("What would payment within 60 days after delivery mean for your price?", Topic.PAYMENT),
        ("Could you deliver faster?", Topic.DELIVERY),
    ],
)
async def test_the_question_decides_the_topic(question, topic):
    assert await TemplateWording().classify(question) is topic


@pytest.mark.parametrize(("asked", "known"), [(Topic.STOCK, Topic.DELIVERY), (Topic.DELIVERY, Topic.STOCK)])
def test_stock_and_delivery_questions_reveal_the_same_fact(profile, asked, known):
    fact = HiddenFact(topic=known, text="The units are already in our warehouse.")
    supplier = profile.model_copy(update={"facts": [fact]})
    state = SupplierState(standing=opening_terms(supplier))
    assert decide(supplier, state, ASK, asked).fact == fact
    assert decide(supplier, state, ASK, Topic.WARRANTY).fact is None


async def test_a_late_counter_does_not_claim_to_be_the_last_word(profile):
    """The supplier can still move a little, so its text must not say otherwise."""
    terms = opening_terms(profile)
    text = await TemplateWording().phrase(
        profile, Decision(status="final", terms=terms, state=SupplierState(standing=terms))
    )
    assert "as far as we can go" not in text
    assert "little room" in text
