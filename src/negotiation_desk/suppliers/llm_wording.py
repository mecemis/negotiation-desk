"""Optional: supplier replies written by a model. The decision is still made in code."""

from collections.abc import Callable
from decimal import Decimal

from langchain_core.messages import HumanMessage

from negotiation_desk.checks.numbers import numbers_in
from negotiation_desk.domain.models import Frozen, Terms
from negotiation_desk.domain.text import describe
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.llm.errors import ModelUnavailable
from negotiation_desk.llm.prompts import load_prompt
from negotiation_desk.suppliers.economics import Decision, SupplierProfile, Topic
from negotiation_desk.suppliers.wording import TemplateWording


class TopicChoice(Frozen):
    topic: Topic


class SupplierText(Frozen):
    text: str


class LlmWording:
    def __init__(self, llm: Llm, on_usage: Callable[[Usage], None]) -> None:
        self._llm = llm
        self._on_usage = on_usage
        self._template = TemplateWording()

    async def classify(self, question: str) -> Topic:
        try:
            choice, usage = await self._llm.structured(
                load_prompt("supplier_topic"), [HumanMessage(question)], TopicChoice
            )
        except ModelUnavailable:
            return await self._template.classify(question)
        self._on_usage(usage)
        return choice.topic

    async def phrase(self, profile: SupplierProfile, decision: Decision) -> str:
        fallback = await self._template.phrase(profile, decision)
        facts = (
            f"Company: {profile.name}\nDecision: {decision.status}\nTerms: {describe(decision.terms)}\n"
            f"Fact to share: {decision.fact.text if decision.fact else 'none'}"
        )
        try:
            answer, usage = await self._llm.structured(
                load_prompt("supplier_wording"), [HumanMessage(facts)], SupplierText
            )
        except ModelUnavailable:
            return fallback
        self._on_usage(usage)
        return answer.text if _only_known_numbers(answer.text, decision.terms) else fallback


def _only_known_numbers(text: str, terms: Terms) -> bool:
    known = {
        Decimal(terms.unit_price) / 100,
        Decimal(terms.delivery_days),
        Decimal(terms.warranty_months),
        Decimal(terms.payment_days),
    }
    return set(numbers_in(text)) <= known
