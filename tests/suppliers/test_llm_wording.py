from negotiation_desk.llm.errors import ModelUnavailable
from negotiation_desk.suppliers.economics import Decision, SupplierState, Topic, opening_terms
from negotiation_desk.suppliers.llm_wording import LlmWording, SupplierText, TopicChoice
from negotiation_desk.suppliers.wording import TemplateWording
from tests.fakes import FakeLlm


def decision(profile) -> Decision:
    terms = opening_terms(profile)
    return Decision(status="counter", terms=terms, state=SupplierState(standing=terms))


async def test_uses_the_model_text_and_reports_usage(profile):
    used = []
    llm = FakeLlm(supplier_wording=SupplierText(text="We can do 1,008 EUR."))
    assert await LlmWording(llm, used.append).phrase(profile, decision(profile)) == "We can do 1,008 EUR."
    assert len(used) == 1


async def test_wording_with_the_floor_price_falls_back_to_the_template(profile):
    llm = FakeLlm(supplier_wording=SupplierText(text="Honestly, 848 EUR would still work for us."))
    text = await LlmWording(llm, lambda _: None).phrase(profile, decision(profile))
    assert text == await TemplateWording().phrase(profile, decision(profile))


async def test_model_outage_falls_back_to_the_template(profile):
    llm = FakeLlm(supplier_wording=ModelUnavailable("x"), supplier_topic=ModelUnavailable("x"))
    wording = LlmWording(llm, lambda _: None)
    assert "1,008" in await wording.phrase(profile, decision(profile))
    assert await wording.classify("Could we pay early?") is Topic.PAYMENT


async def test_classifies_with_the_model(profile):
    llm = FakeLlm(supplier_topic=TopicChoice(topic=Topic.STOCK))
    assert await LlmWording(llm, lambda _: None).classify("Anything lying around?") is Topic.STOCK
