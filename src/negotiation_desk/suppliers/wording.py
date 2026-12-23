"""How a simulated supplier puts its decision into words."""

import re
from typing import Protocol

from negotiation_desk.domain.models import Terms
from negotiation_desk.domain.text import describe
from negotiation_desk.suppliers.economics import Decision, SupplierProfile, Topic

_KEYWORDS: dict[Topic, str] = {
    Topic.PAYMENT: r"pay|paid|cash|invoice|financ|upfront|prepa",
    Topic.WARRANTY: r"warrant|guarantee|repair|support",
    Topic.STOCK: r"stock|warehouse|inventor|availab",
    Topic.DELIVERY: r"deliver|ship|lead time|faster|sooner|schedule",
    Topic.VOLUME: r"volume|quantity|bulk|larger order|discount",
}

_PAYMENT_DATE = re.compile(r"\b(?:after|on|upon|from) delivery\b")  # says when to pay, not how to ship


class Wording(Protocol):
    async def classify(self, question: str) -> Topic: ...

    async def phrase(self, profile: SupplierProfile, decision: Decision) -> str: ...


class TemplateWording:
    """Fixed sentences: repeatable and free, so evaluations use it."""

    async def classify(self, question: str) -> Topic:
        asked = " ".join(re.findall(r"[^.!?]*\?", question))
        text = _PAYMENT_DATE.sub("", (asked or question).lower())
        hits = {topic: len(re.findall(pattern, text)) for topic, pattern in _KEYWORDS.items()}
        best = max(hits, key=lambda topic: hits[topic])
        return best if hits[best] else Topic.OTHER

    async def phrase(self, profile: SupplierProfile, decision: Decision) -> str:
        offer = describe(decision.terms)
        match decision.status:
            case "accepted":
                return f"Agreed. We can do {offer}."
            case "final":
                return f"We have very little room left. We can offer {offer}."
            case "counter":
                return f"We cannot accept that, but we can offer {offer}."
            case "answer":
                answer = decision.fact.text if decision.fact else "There is nothing special to add on that."
                return f"{answer} Our current offer is {offer}."


def opening_text(profile: SupplierProfile, terms: Terms) -> str:
    return f"Thank you for your request. {profile.name} can offer {describe(terms)}."
