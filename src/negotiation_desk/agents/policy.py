"""What a negotiator sees, and what it must be able to do."""

from typing import Protocol

from pydantic import Field

from negotiation_desk.domain.models import Frozen, NegotiatorAction, RequestBrief, Terms
from negotiation_desk.domain.trades import TradeValues
from negotiation_desk.knowledge.notes import Note
from negotiation_desk.llm.client import Usage


class Exchange(Frozen):
    """One past round with one supplier."""

    round: int
    ours: str
    theirs: str
    terms: Terms


class SupplierView(Frozen):
    """Everything a negotiator may know. The budget cap is deliberately not here."""

    brief: RequestBrief
    round: int
    rounds_left: int
    standing: Terms
    standing_ok: bool
    competing: list[Terms]
    target_price: int
    history: list[Exchange]
    strategy: str | None = None
    trade_values: TradeValues | None = None
    rejection: str | None = None  # why the buyer turned down the last result, without amounts
    notes: list[Note] = Field(default_factory=list)  # what our files say about this supplier


class NegotiatorPolicy(Protocol):
    async def draft(
        self, view: SupplierView, feedback: list[str]
    ) -> tuple[NegotiatorAction, list[Usage]]: ...


class Strategist(Protocol):
    async def plan(
        self, views: dict[str, SupplierView], rejection: str | None
    ) -> tuple[dict[str, str], list[Usage]]: ...


class NoStrategy:
    async def plan(
        self, views: dict[str, SupplierView], rejection: str | None
    ) -> tuple[dict[str, str], list[Usage]]:
        return {}, []
