"""Turns free text into a request. The model copies what the text says, code interprets it."""

import re
from typing import Literal

from langchain_core.messages import HumanMessage

from negotiation_desk.checks.numbers import parse_amount, redact_amounts
from negotiation_desk.domain.models import Frozen, Priorities, Request
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.llm.prompts import load_prompt

BASE_WEIGHTS = {"price": 40, "delivery": 20, "warranty": 20, "payment": 20}
EMPHASIS_BONUS = 20
_FULL_WEIGHT = 100
_OTHER_CURRENCY = re.compile(
    r"[$£¥₺₹]|\b(?:usd|gbp|chf|jpy|try|tl|inr|cny|dollars?|pounds?|francs?|lira|yen)\b", re.IGNORECASE
)


class IntakeDraft(Frozen):
    item: str | None
    quantity: int | None
    budget_text: str | None
    budget_is_per_unit: bool = False
    latest_delivery_days: int | None
    emphasis: list[Literal["price", "delivery", "warranty", "payment"]]


async def read_request(llm: Llm, text: str) -> tuple[Request | list[str], list[Usage]]:
    draft, usage = await llm.structured(load_prompt("intake"), [HumanMessage(text)], IntakeDraft)
    return to_request(draft), [usage]


def to_request(draft: IntakeDraft) -> Request | list[str]:
    """The request, or the questions that are still open."""
    questions = []
    if not draft.item:
        questions.append("What do you want to buy?")
    if not draft.quantity or draft.quantity < 1:
        questions.append("How many units do you need?")
    budget, budget_question = _budget(draft)
    if budget_question:
        questions.append(budget_question)
    if not draft.latest_delivery_days or draft.latest_delivery_days < 1:
        questions.append("What is the delivery deadline, in days?")
    if questions or not (draft.item and draft.quantity and budget and draft.latest_delivery_days):
        return questions
    return Request(
        item=redact_amounts(draft.item, [budget, budget // draft.quantity]),
        quantity=draft.quantity,
        budget_total=budget,
        latest_delivery_days=draft.latest_delivery_days,
        priorities=priorities_for(set(draft.emphasis)),
    )


def _budget(draft: IntakeDraft) -> tuple[int | None, str | None]:
    text = draft.budget_text or ""
    if _OTHER_CURRENCY.search(text):
        return None, "Suppliers quote in euros. What is your budget in euros?"
    amount = parse_amount(text)
    if amount is None:
        return None, "What is your total budget, in euros?"
    quantity = max(draft.quantity or 1, 1)
    total = amount * quantity if draft.budget_is_per_unit else amount
    if total < quantity:
        return None, "That is less than one cent per unit. What is your total budget, in euros?"
    return total, None


def priorities_for(emphasis: set[str]) -> Priorities:
    raw = {k: v + (EMPHASIS_BONUS if k in emphasis else 0) for k, v in BASE_WEIGHTS.items()}
    total = sum(raw.values())
    scaled = {k: v * _FULL_WEIGHT // total for k, v in raw.items()}
    remainder = _FULL_WEIGHT - sum(scaled.values())
    return Priorities(**(scaled | {"price": scaled["price"] + remainder}))
