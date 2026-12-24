"""Domain models. Money is always in integer cents, currency EUR."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

TermField = Literal["unit_price", "delivery_days", "warranty_months", "payment_days"]
ActionKind = Literal["ask", "offer", "propose_accept", "withdraw"]
ReplyStatus = Literal["counter", "accepted", "final", "answer"]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class Terms(Frozen):
    unit_price: int = Field(gt=0)
    delivery_days: int = Field(gt=0)
    warranty_months: Literal[12, 24, 36]
    payment_days: Literal[0, 30, 60]


class Priorities(Frozen):
    price: int = Field(ge=0)
    delivery: int = Field(ge=0)
    warranty: int = Field(ge=0)
    payment: int = Field(ge=0)

    @model_validator(mode="after")
    def _sum_to_100(self) -> Self:
        if self.price + self.delivery + self.warranty + self.payment != 100:
            raise ValueError("priorities must sum to 100")
        return self


class RequestBrief(Frozen):
    """What suppliers and LLMs may see. It has no budget."""

    item: str
    quantity: int
    latest_delivery_days: int
    priorities: Priorities


class Request(Frozen):
    item: str = Field(min_length=1)
    quantity: int = Field(gt=0)
    budget_total: int = Field(gt=0)
    latest_delivery_days: int = Field(gt=0)
    priorities: Priorities

    @model_validator(mode="after")
    def _at_least_one_cent_per_unit(self) -> Self:
        if self.unit_cap < 1:
            raise ValueError("the budget is below one cent per unit")
        return self

    @property
    def unit_cap(self) -> int:
        return self.budget_total // self.quantity

    def public_brief(self) -> RequestBrief:
        return RequestBrief(
            item=self.item,
            quantity=self.quantity,
            latest_delivery_days=self.latest_delivery_days,
            priorities=self.priorities,
        )


class Offer(Frozen):
    supplier_id: str
    round: int
    terms: Terms


class Claim(Frozen):
    """A statement about another supplier's offer, declared so that code can verify it."""

    field: TermField
    value: int


class NegotiatorAction(Frozen):
    kind: ActionKind
    message: str
    terms: Terms | None = None
    claims: list[Claim] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)  # ids of the notes it relies on

    @model_validator(mode="after")
    def _offer_has_terms(self) -> Self:
        if self.kind == "offer" and self.terms is None:
            raise ValueError("an offer needs terms")
        return self


class OutboundMessage(Frozen):
    message_id: str
    run_id: str
    supplier_id: str
    round: int
    action: NegotiatorAction


class SupplierReply(Frozen):
    status: ReplyStatus
    terms: Terms
    text: str
