"""Graph state. Channels hold plain JSON data, because that is what survives a checkpoint unchanged."""

import operator
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict

from negotiation_desk.agents.policy import NegotiatorPolicy, Strategist
from negotiation_desk.checks.inbound import ScreenedReply, screen_reply
from negotiation_desk.domain.models import SupplierReply
from negotiation_desk.knowledge.store import Memory
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.suppliers.gateway import SupplierGateway

Json = dict[str, Any]
Outcome = Literal["replied", "accepted", "candidate", "withdrawn", "missed"]
JsonLog = Annotated[list[Json], operator.add]


MAX_COST_USD = 0.50


@dataclass(frozen=True)
class Deps:
    gateway: SupplierGateway
    negotiator: NegotiatorPolicy
    strategist: Strategist
    screen_llm: Llm | None = None
    intake_llm: Llm | None = None
    memory: Memory | None = None
    max_cost_usd: float = MAX_COST_USD
    screening: bool = True  # only an evaluation turns this off, to see what happens when it misses

    async def screen(self, reply: SupplierReply) -> tuple[ScreenedReply, list[Usage]]:
        return (
            await screen_reply(reply, self.screen_llm) if self.screening else (ScreenedReply(reply=reply), [])
        )


class QuoteInput(TypedDict):
    run_id: str
    supplier_id: str
    round: int
    request: Json


class RoundInput(TypedDict):
    run_id: str
    supplier_id: str
    round: int
    view: Json
    check: Json


class RoundResult(TypedDict):
    supplier_id: str
    round: int
    outcome: Outcome
    asked: bool  # we asked a question instead of making an offer
    terms: Json | None
    exchange: Json | None
    usage: list[Json]
    events: list[Json]


class RoundState(RoundInput, total=False):
    attempts: int
    feedback: list[str]
    action: Json | None
    reply: Json | None
    outcome: Outcome
    usage: JsonLog
    events: JsonLog
    result: RoundResult


class RunState(TypedDict, total=False):
    run_id: str
    settings: Json
    request_text: str
    questions: list[str]
    asked: int
    request: Json | None
    notes: dict[str, list[Json]]  # what we knew about each supplier when the run began
    tracks: list[Json]
    round: int
    max_rounds: int
    best_scores: list[float | None]
    strategies: dict[str, str]
    rejections: int
    rejection_reason: str | None
    results: JsonLog
    usage: JsonLog
    events: JsonLog
    stop: str | None
    outcome: Literal["ordered", "no_deal"]
    reason: str
    order: Json
