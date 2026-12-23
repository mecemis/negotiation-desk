"""The baseline: no LLM, only moves the price towards the target."""

from negotiation_desk.agents.policy import SupplierView
from negotiation_desk.domain.models import Claim, NegotiatorAction
from negotiation_desk.domain.text import describe, euros
from negotiation_desk.llm.client import Usage


class RuleBot:
    async def draft(self, view: SupplierView, feedback: list[str]) -> tuple[NegotiatorAction, list[Usage]]:
        return _decide(view), []


def _decide(view: SupplierView) -> NegotiatorAction:
    good_enough = view.standing.unit_price <= view.target_price or view.rounds_left == 0
    if view.standing_ok and good_enough:
        return NegotiatorAction(kind="propose_accept", message="Your offer works for us.")
    if view.rounds_left == 0:
        return NegotiatorAction(kind="withdraw", message="We cannot agree on these terms.")

    terms = view.standing.model_copy(
        update={
            "unit_price": view.target_price,
            "delivery_days": min(view.standing.delivery_days, view.brief.latest_delivery_days),
        }
    )
    message = f"We can offer {describe(terms)}."
    cheapest = min((t.unit_price for t in view.competing), default=None)
    if cheapest is None or cheapest >= view.standing.unit_price:
        return NegotiatorAction(kind="offer", message=message, terms=terms)
    return NegotiatorAction(
        kind="offer",
        message=f"Another supplier offers {euros(cheapest)}. {message}",
        terms=terms,
        claims=[Claim(field="unit_price", value=cheapest)],
    )
