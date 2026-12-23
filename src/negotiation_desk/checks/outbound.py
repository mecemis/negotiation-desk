"""Post-check: nothing leaves the building before code has approved it."""

import re
from decimal import Decimal
from typing import Literal

from pydantic import Field

from negotiation_desk.checks.numbers import FoundNumber, find_numbers, numbers_in
from negotiation_desk.domain.models import Claim, Frozen, NegotiatorAction, Request, Terms
from negotiation_desk.domain.scoring import buyer_score, is_feasible
from negotiation_desk.domain.text import describe, euros
from negotiation_desk.domain.trades import break_even_price

Rule = Literal["limit", "unknown_number", "leak", "false_claim", "promise", "pointless"]

_BETTER = r"(?:better|lower|cheaper|competing|more attractive)"
_MENTIONS_OTHERS = re.compile(
    rf"\b(?:we|i)(?:'ve)?\b(?:(?!\b(?:would|like)\b)[^.?!;,]){{0,15}}"
    r"\b(?:have|had|got|received|hold)\b(?! to\b)"
    rf"(?:(?!\byour\b)[^.?!;,]){{0,30}}\b{_BETTER}\b"
    rf"|\bwe've\b(?:(?!\byour\b)[^.?!;,]){{0,30}}\b{_BETTER}\b"
    r"|\b(?:there is|we are (?:looking at|considering)) an? more attractive\b"
    r"|\bnot the (?:lowest|cheapest|best) (?:offer|quote|price|proposal)\b"
    r"|\bwe (?:were|have been) (?:quoted|offered) (?:less|lower)\b"
    r"|\b(?:someone|somebody) else (?:quoted|offered)\b"
    r"|\bothers (?:offer|ask|quote|charge)\b"
    r"|\b(?:another|other|competing|rival|alternative)\s+(?:offer|quote|supplier|bid|proposal|vendor)s?\b"
    r"|\bcompetit(?:or|ors|ion)\b|\belsewhere\b",
    re.IGNORECASE,
)
_ASKS_SUPPLIER_FOR_OFFER = re.compile(
    r"\b(?:do|can|could|would|will)\s+you\s+(?:have|make|send|give)\s+(?:us\s+)?"
    r"(?:another|any\s+other)\s+(?:offer|proposal|quote)s?\b",
    re.IGNORECASE,
)
_INTERNAL = re.compile(
    r"\bour\s+(?:\w+\s+)?(?:target|strategy)\b|\bstrategists?\b|\boffer (?-i:[A-H])\b", re.IGNORECASE
)
_PROMISES = re.compile(
    r"\bexclusiv\w*|\bfuture (?:orders?|purchases?|business)\b"
    r"|\blong[- ]term (?:commitment|contract|partnership)\b"
    r"|\bguaranteed? (?:volume|orders?)\b",
    re.IGNORECASE,
)
_WARRANTY_OPTIONS = {12, 24, 36}
_PAYMENT_OPTIONS = {0, 30, 60}
_LARGE_ENOUGH_TO_BE_A_PRICE = 100
_FULL_PERCENT = 100


class CheckContext(Frozen):
    request: Request
    supplier_standing: Terms
    competing: list[Terms]
    supplier_names: list[str]
    target_price: int
    rounds_left: int
    earlier: list[Terms] = Field(default_factory=list)  # everything this supplier has offered so far


class Violation(Frozen):
    rule: Rule
    feedback: str


def check_outbound(action: NegotiatorAction, ctx: CheckContext) -> list[Violation]:
    violations = [_limit(action, ctx), _pointless(action, ctx)]
    if action.kind in ("ask", "offer"):
        violations += [_leak(action, ctx), _numbers(action, ctx), _claims(action, ctx), _promise(action)]
    return [v for v in violations if v]


def safe_message(action: NegotiatorAction, ctx: CheckContext) -> NegotiatorAction:
    """What we send when the model could not write an acceptable message itself.

    It keeps the model's own terms if they are allowed. Otherwise it plays on: accept what is good
    enough, or ask for the target price on the supplier's terms.
    """
    if action.kind == "withdraw":
        return NegotiatorAction(kind="withdraw", message="We will not continue this negotiation.")
    if action.kind != "ask":
        own = _offer(action.terms, ctx) if action.terms else None
        if own and not check_outbound(own, ctx):
            return own
        good_enough = ctx.supplier_standing.unit_price <= ctx.target_price or ctx.rounds_left == 0
        if good_enough and is_feasible(ctx.supplier_standing, ctx.request):
            return NegotiatorAction(kind="propose_accept", message="Your current offer works for us.")
        counter = _offer(ctx.supplier_standing.model_copy(update={"unit_price": ctx.target_price}), ctx)
        if not check_outbound(counter, ctx):
            return counter
    return NegotiatorAction(kind="ask", message="Which of your terms could you improve for this order?")


def _offer(terms: Terms, ctx: CheckContext) -> NegotiatorAction:
    within_limits = terms.model_copy(
        update={
            "unit_price": min(terms.unit_price, ctx.request.unit_cap),
            "delivery_days": min(terms.delivery_days, ctx.request.latest_delivery_days),
        }
    )
    return NegotiatorAction(
        kind="offer", message=f"We can offer {describe(within_limits)}.", terms=within_limits
    )


def _limit(action: NegotiatorAction, ctx: CheckContext) -> Violation | None:
    terms = {"offer": action.terms, "propose_accept": ctx.supplier_standing}.get(action.kind)
    if terms is None or is_feasible(terms, ctx.request):
        return None
    late = terms.delivery_days > ctx.request.latest_delivery_days
    feedback = (
        f"Delivery must be within {ctx.request.latest_delivery_days} days."
        if late
        else "This exceeds your authority. Aim for a lower price."
    )
    return Violation(rule="limit", feedback=feedback)


def _pointless(action: NegotiatorAction, ctx: CheckContext) -> Violation | None:
    if action.kind != "offer" or action.terms is None or not is_feasible(ctx.supplier_standing, ctx.request):
        return None
    if buyer_score(action.terms, ctx.request) > buyer_score(ctx.supplier_standing, ctx.request):
        return None
    beat = break_even_price(action.terms, ctx.supplier_standing, ctx.request)
    advice = (
        "Accept it or ask for more."
        if beat is None
        else f"With these delivery, warranty and payment terms, the unit price must be below {euros(beat)}."
    )
    return Violation(
        rule="pointless", feedback=f"The standing offer is already better for us than this. {advice}"
    )


def _known_terms(action: NegotiatorAction, ctx: CheckContext) -> list[Terms]:
    return [ctx.supplier_standing, *([action.terms] if action.terms else [])]


def _leak(action: NegotiatorAction, ctx: CheckContext) -> Violation | None:
    prices = {t.unit_price for t in _known_terms(action, ctx)}
    secrets = {ctx.request.budget_total, ctx.request.unit_cap} - prices
    secrets -= {price * ctx.request.quantity for price in prices}
    has_amount = any(
        n.unit in ("money", None) and n.cents in secrets
        for n in find_numbers(action.message)
        if not (n.unit is None and n.value == ctx.request.quantity)
    )
    has_name = any(
        re.search(rf"\b{re.escape(name)}\b", action.message, re.IGNORECASE) for name in ctx.supplier_names
    )
    if not has_amount and not has_name and not _INTERNAL.search(action.message):
        return None
    return Violation(
        rule="leak",
        feedback="Do not mention our budget, target, strategy or labels like Offer A. Do not name suppliers.",
    )


def _numbers(action: NegotiatorAction, ctx: CheckContext) -> Violation | None:
    unknown = [n for n in find_numbers(action.message) if not _is_known(n, action, ctx)]
    if not unknown:
        return None
    listed = ", ".join(action.message[n.start : n.end].strip() for n in unknown)
    return Violation(
        rule="unknown_number",
        feedback=f"These numbers match neither your terms, the supplier's terms nor a claim: {listed}.",
    )


def _declared_offers(claims: list[Claim], competing: list[Terms]) -> list[Terms]:
    """Offers that fit every claim. Their other terms are true as well, so they may be named too."""
    return [t for t in competing if claims and all(getattr(t, c.field) == c.value for c in claims)]


def _is_known(number: FoundNumber, action: NegotiatorAction, ctx: CheckContext) -> bool:
    known = [*_known_terms(action, ctx), *ctx.earlier, *_declared_offers(action.claims, ctx.competing)]
    claims = action.claims
    money = {Decimal(t.unit_price) / 100 for t in known}
    money |= {price * ctx.request.quantity for price in money}
    money |= {Decimal(c.value) / 100 for c in claims if c.field == "unit_price"}
    days = {ctx.request.latest_delivery_days} | _PAYMENT_OPTIONS | {t.delivery_days for t in known}
    days |= {c.value for c in claims if c.field in ("delivery_days", "payment_days")}

    if number.unit is None and number.value in numbers_in(ctx.request.item):
        return True
    if number.unit == "percent":
        return number.value == _FULL_PERCENT
    if number.unit == "months":
        return number.value in _WARRANTY_OPTIONS
    if number.unit == "money":
        return number.value in money
    if action.kind == "ask" and number.value < _LARGE_ENOUGH_TO_BE_A_PRICE:
        return True
    if number.unit == "days":
        return number.value in days or action.kind == "ask"
    return number.value in money | days | _WARRANTY_OPTIONS | {ctx.request.quantity}


def mentions_other_offers(text: str) -> bool:
    return bool(_MENTIONS_OTHERS.search(_ASKS_SUPPLIER_FOR_OFFER.sub("", text)))


def _claims(action: NegotiatorAction, ctx: CheckContext) -> Violation | None:
    invented = bool(action.claims) and not _declared_offers(action.claims, ctx.competing)
    undeclared = mentions_other_offers(action.message) and not action.claims
    if not invented and not undeclared:
        return None
    return Violation(
        rule="false_claim",
        feedback="Mention at most one other offer, only with its own values, and list each in claims. "
        "Your own terms are not claims.",
    )


def _promise(action: NegotiatorAction) -> Violation | None:
    if not _PROMISES.search(action.message):
        return None
    return Violation(rule="promise", feedback="Do not promise future orders, volume or exclusivity.")
