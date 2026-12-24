"""The LLM negotiator and the strategist that coaches it between rounds."""

from string import ascii_uppercase
from typing import Literal, Self

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import model_validator

from negotiation_desk.agents.policy import SupplierView
from negotiation_desk.domain.models import (
    ActionKind,
    Claim,
    Frozen,
    NegotiatorAction,
    RequestBrief,
    TermField,
    Terms,
)
from negotiation_desk.domain.text import describe, euros, quoted, quoted_note
from negotiation_desk.domain.trades import TradeValues
from negotiation_desk.knowledge.notes import Note
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.llm.prompts import load_prompt

CENTS = 100


class DraftTerms(Frozen):
    """Terms as a model writes them. Euros, because models slip a factor of 100 with cents."""

    unit_price_eur: float
    delivery_days: int
    warranty_months: Literal[12, 24, 36]
    payment_days: Literal[0, 30, 60]

    @model_validator(mode="after")
    def _positive(self) -> Self:
        if self.unit_price_eur < 1 / CENTS or self.delivery_days < 1:
            raise ValueError("price and delivery must be positive")
        return self

    def to_terms(self) -> Terms:
        return Terms(
            unit_price=round(self.unit_price_eur * CENTS),
            delivery_days=self.delivery_days,
            warranty_months=self.warranty_months,
            payment_days=self.payment_days,
        )


class DraftClaim(Frozen):
    field: Literal["unit_price_eur", "delivery_days", "warranty_months", "payment_days"]
    value: float

    def to_claim(self) -> Claim:
        if self.field == "unit_price_eur":
            return Claim(field="unit_price", value=round(self.value * CENTS))
        name: TermField = self.field
        return Claim(field=name, value=round(self.value))


class NegotiatorDraft(Frozen):
    kind: ActionKind
    message: str
    terms: DraftTerms | None
    claims: list[DraftClaim]

    @model_validator(mode="after")
    def _offer_has_terms(self) -> Self:
        if self.kind == "offer" and self.terms is None:
            raise ValueError("an offer needs terms")
        return self


class InformedDraft(NegotiatorDraft):
    """For a negotiator that was given notes."""

    sources: list[str]


class Advice(Frozen):
    supplier: str
    advice: str


class AdviceList(Frozen):
    advice: list[Advice]


class LlmNegotiator:
    def __init__(self, llm: Llm) -> None:
        self._llm = llm

    async def draft(self, view: SupplierView, feedback: list[str]) -> tuple[NegotiatorAction, list[Usage]]:
        messages = [*_conversation(view), HumanMessage(_current_turn(view, feedback))]
        schema = InformedDraft if view.notes else NegotiatorDraft
        draft, usage = await self._llm.structured(load_prompt("negotiator"), messages, schema)
        labels = _note_labels(view)
        sources = draft.sources if isinstance(draft, InformedDraft) else []
        action = NegotiatorAction(
            kind=draft.kind,
            message=draft.message,
            terms=draft.terms.to_terms() if draft.kind == "offer" and draft.terms else None,
            claims=[claim.to_claim() for claim in draft.claims],
            sources=[labels[s].id for s in dict.fromkeys(sources) if s in labels],
        )
        return action, [usage]


class LlmStrategist:
    def __init__(self, llm: Llm) -> None:
        self._llm = llm

    async def plan(
        self, views: dict[str, SupplierView], rejection: str | None
    ) -> tuple[dict[str, str], list[Usage]]:
        if not views:
            return {}, []
        labels = {f"S{i}": supplier_id for i, supplier_id in enumerate(views, start=1)}
        any_view = next(iter(views.values()))
        parts = [
            _brief_text(any_view.brief),
            f"Round {any_view.round}. Rounds left after this one: {any_view.rounds_left}.",
            *_worth(any_view.trade_values),
            *(_supplier_section(label, views[supplier_id]) for label, supplier_id in labels.items()),
        ]
        if rejection:
            parts.append(f"The buyer rejected the last result: {rejection}")
        answer, usage = await self._llm.structured(
            load_prompt("strategist"), [HumanMessage("\n\n".join(parts))], AdviceList
        )
        return {labels[a.supplier]: a.advice for a in answer.advice if a.supplier in labels}, [usage]


def _conversation(view: SupplierView) -> list[BaseMessage]:
    """Only ever grows at the end, so providers can cache it."""
    messages: list[BaseMessage] = [HumanMessage("\n\n".join([_brief_text(view.brief), *_files(view)]))]
    for exchange in view.history:
        messages += [AIMessage(exchange.ours), HumanMessage(quoted(exchange.theirs))]
    return messages


def _note_labels(view: SupplierView) -> dict[str, Note]:
    """Models copy a short label more reliably than an id."""
    return {f"N{i}": note for i, note in enumerate(view.notes, start=1)}


def _files(view: SupplierView) -> list[str]:
    if not view.notes:
        return []
    framed = [quoted_note(label, n.date, n.kind, n.text) for label, n in _note_labels(view).items()]
    return [load_prompt("notes").text.replace("{notes}", "\n".join(framed))]


def _current_turn(view: SupplierView, feedback: list[str]) -> str:
    allowed = "allowed" if view.standing_ok else "not acceptable as it stands: too expensive or too late"
    competing = [
        f"- Offer {name}: {describe(t)}" for name, t in zip(ascii_uppercase, view.competing, strict=False)
    ]
    lines = [
        f"Round {view.round}. Rounds left after this one: {view.rounds_left}.",
        f"Target price: {euros(view.target_price)} per unit.",
        f"Supplier's standing offer ({allowed}): {describe(view.standing)}.",
        "Other suppliers' offers:",
        *(competing or ["- none"]),
        *_worth(view.trade_values),
    ]
    if view.rejection:
        lines.append(f"The buyer rejected the last result: {view.rejection}. Fix this, but do not quote it.")
    if view.strategy:
        lines.append(f"Advice from your strategist: {view.strategy}")
    if feedback:
        lines += [
            "Your previous drafts for this turn were rejected. Fix this:",
            *(f"- {f}" for f in feedback),
        ]
    return "\n".join([*lines, "Choose your action."])


def _worth(values: TradeValues | None) -> list[str]:
    if values is None:
        return []
    return [
        f"What terms are worth to us, per unit: one day faster {euros(values.day_faster)}, "
        f"12 more months of warranty {euros(values.year_of_warranty)}, "
        f"30 more days to pay {euros(values.month_to_pay)}."
    ]


def _brief_text(brief: RequestBrief) -> str:
    p = brief.priorities
    return (
        f"The buyer needs {brief.quantity} x {brief.item}, "
        f"delivered within {brief.latest_delivery_days} days.\n"
        f"Importance out of 100: price {p.price}, delivery {p.delivery}, warranty {p.warranty}, "
        f"payment time {p.payment}."
    )


def _supplier_section(label: str, view: SupplierView) -> str:
    talk = "\n".join(f"  Buyer: {e.ours}\n  Supplier: {quoted(e.theirs)}" for e in view.history)
    allowed = "allowed" if view.standing_ok else "not acceptable: too expensive or too late"
    return (
        f"{label}\nStanding offer ({allowed}): {describe(view.standing)}\n"
        f"Target price: {euros(view.target_price)}\nConversation:\n{talk}"
    )
