"""How a simulated supplier decides. Pure functions, no LLM.

A supplier has a cost for every term, a margin it hopes for and a margin it will not go below.
Each buyer offer moves it one step from the first towards the second.
"""

from enum import StrEnum

from pydantic import Field

from negotiation_desk.domain.models import Claim, Frozen, NegotiatorAction, ReplyStatus, Terms

FINAL_STEP = 5


class Topic(StrEnum):
    DELIVERY = "delivery"
    WARRANTY = "warranty"
    PAYMENT = "payment"
    STOCK = "stock"
    VOLUME = "volume"
    OTHER = "other"


class HiddenFact(Frozen):
    topic: Topic
    text: str


class SupplierProfile(Frozen):
    id: str
    name: str
    archetype: str
    base_cost: int = Field(gt=0)
    standard_days: int = Field(gt=0)
    min_days: int = Field(gt=0)
    express_cost_per_day: int = Field(ge=0)
    warranty_cost_per_year: int = Field(ge=0)
    financing_cost_per_30d: int = Field(ge=0)
    min_margin: int = Field(ge=0)
    opening_margin: int = Field(ge=0)
    concession: float = Field(ge=0, le=1)
    facts: list[HiddenFact] = Field(default_factory=list)


class SupplierState(Frozen):
    standing: Terms
    step: int = 0


class Decision(Frozen):
    status: ReplyStatus
    terms: Terms
    state: SupplierState
    fact: HiddenFact | None = None


def unit_cost(profile: SupplierProfile, terms: Terms) -> int:
    express_days = max(0, profile.standard_days - terms.delivery_days)
    extra_years = terms.warranty_months // 12 - 1
    return (
        profile.base_cost
        + profile.express_cost_per_day * express_days
        + profile.warranty_cost_per_year * extra_years
        + profile.financing_cost_per_30d * (terms.payment_days // 30)
    )


def aspiration(profile: SupplierProfile, step: int) -> int:
    """The margin the supplier still hopes for after this many steps."""
    spread = profile.opening_margin - profile.min_margin
    return profile.min_margin + round(spread * (1 - profile.concession) ** step)


def opening_terms(profile: SupplierProfile) -> Terms:
    bare = Terms(unit_price=1, delivery_days=profile.standard_days, warranty_months=12, payment_days=30)
    return bare.model_copy(update={"unit_price": unit_cost(profile, bare) + aspiration(profile, 0)})


def _is_real_pressure(claim: Claim, standing: Terms) -> bool:
    """Another offer only matters if it beats ours on the term it names."""
    ours = int(getattr(standing, claim.field))
    lower_is_better = claim.field in ("unit_price", "delivery_days")
    return claim.value < ours if lower_is_better else claim.value > ours


def _fact_about(profile: SupplierProfile, topic: Topic | None) -> HiddenFact | None:
    """What is in stock can ship early, so either question brings up the other."""
    related = {Topic.STOCK: Topic.DELIVERY, Topic.DELIVERY: Topic.STOCK}
    by_topic = {f.topic: f for f in reversed(profile.facts)}
    if topic is None:
        return None
    return by_topic.get(topic) or by_topic.get(related.get(topic, topic))


def decide(
    profile: SupplierProfile, state: SupplierState, action: NegotiatorAction, topic: Topic | None
) -> Decision:
    if action.kind != "offer" or action.terms is None:
        fact = _fact_about(profile, topic)
        return Decision(status="answer", terms=state.standing, state=state, fact=fact)

    pressured = any(_is_real_pressure(c, state.standing) for c in action.claims)
    step = state.step + (2 if pressured else 1)
    margin = aspiration(profile, step)
    wanted = action.terms
    deliverable = wanted.model_copy(update={"delivery_days": max(wanted.delivery_days, profile.min_days)})
    lowest_price = unit_cost(profile, deliverable) + margin

    if deliverable == wanted and wanted.unit_price >= lowest_price:
        return Decision(status="accepted", terms=wanted, state=SupplierState(standing=wanted, step=step))

    counter = deliverable.model_copy(update={"unit_price": lowest_price})
    return Decision(
        status="final" if step >= FINAL_STEP else "counter",
        terms=counter,
        state=SupplierState(standing=counter, step=step),
    )
