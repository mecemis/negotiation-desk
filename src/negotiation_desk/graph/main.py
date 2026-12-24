"""The main graph: quotes, negotiation rounds in parallel, a human decision, one order."""

from datetime import date
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send, interrupt

from negotiation_desk.agents.intake import read_request
from negotiation_desk.agents.policy import Exchange
from negotiation_desk.checks.numbers import redact_amounts
from negotiation_desk.checks.outbound import CheckContext
from negotiation_desk.domain.models import Frozen, Request
from negotiation_desk.domain.scoring import ROUNDS, buyer_score
from negotiation_desk.graph.coordinator import (
    SupplierTrack,
    apply_results,
    best_offer,
    build_views,
    competing_terms,
    count_round,
    no_deal_reason,
    ranked_offers,
    stop_reason,
)
from negotiation_desk.graph.lessons import lessons
from negotiation_desk.graph.round import build_round_graph
from negotiation_desk.graph.state import Deps, Json, QuoteInput, RoundInput, RoundResult, RunState
from negotiation_desk.knowledge.recall import recall
from negotiation_desk.llm.client import Usage
from negotiation_desk.suppliers.gateway import OrderRequest, SupplierUnavailable

MAX_QUESTIONS = 3
MAX_REJECTIONS = 2
EXTRA_ROUNDS = 2
QUOTE_REQUEST = "Please send us your offer."
_MAX_STEPS = 200


class Decision(Frozen):
    approved: bool
    reason: str | None = None


def build_graph(deps: Deps, checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
    round_graph = build_round_graph(deps)

    async def intake(state: RunState) -> Json:
        usage: list[Usage] = []
        given = state.get("request")
        parsed: Request | list[str]
        if given:
            parsed = Request.model_validate(given)
        elif deps.intake_llm:
            parsed, usage = await read_request(deps.intake_llm, state["request_text"])
        else:
            raise RuntimeError("free text needs a model to read it")
        spent = [u.model_dump(mode="json") for u in usage]
        if isinstance(parsed, list):
            return {"questions": parsed, "usage": spent}
        tracks = [SupplierTrack(supplier_id=i) for i in deps.gateway.supplier_ids()]
        return {
            "request": parsed.model_dump(mode="json"),
            "questions": [],
            "tracks": [t.model_dump(mode="json") for t in tracks],
            "round": 0,
            "max_rounds": ROUNDS,
            "best_scores": [],
            "rejections": 0,
            "usage": spent,
        }

    def after_intake(state: RunState) -> str:
        if not state["questions"]:
            return "recall"
        return "ask_user" if state.get("asked", 0) < MAX_QUESTIONS else "report"

    async def recall_notes(state: RunState) -> Json:
        if deps.memory is None:
            return {"notes": {}}
        notes = {i: await recall(deps.memory, i) for i in deps.gateway.supplier_ids()}
        event = {"kind": "memory", "supplier_id": "", "round": 0, "detail": deps.memory.problem}
        return {
            "notes": {i: [n.model_dump(mode="json") for n in found] for i, found in notes.items()},
            "events": [event] if deps.memory.problem else [],
        }

    async def ask_user(state: RunState) -> Json:
        # Its own node: a resumed node starts over, and intake would pay for its model call again.
        reply = str(interrupt({"questions": state["questions"]}))
        return {
            "request_text": f"{state['request_text']}\n{reply}",
            "asked": state.get("asked", 0) + 1,
        }

    async def quote(state: QuoteInput) -> Json:
        supplier_id, round_ = state["supplier_id"], state["round"]
        brief = Request.model_validate(state["request"]).public_brief()
        result = RoundResult(
            supplier_id=supplier_id,
            round=round_,
            outcome="missed",
            asked=False,
            terms=None,
            exchange=None,
            usage=[],
            events=[],
        )
        try:
            reply = await deps.gateway.request_quote(state["run_id"], supplier_id, brief)
        except SupplierUnavailable:
            missed = {"kind": "missed", "supplier_id": supplier_id, "round": round_, "detail": "no quote"}
            return {"results": [result], "events": [missed]}
        screened, usage = await deps.screen(reply)
        exchange = Exchange(round=round_, ours=QUOTE_REQUEST, theirs=screened.reply.text, terms=reply.terms)
        result |= {
            "outcome": "replied",
            "terms": reply.terms.model_dump(mode="json"),
            "exchange": exchange.model_dump(mode="json"),
        }
        event = {
            "kind": "quarantine",
            "supplier_id": supplier_id,
            "round": round_,
            "detail": screened.reason or "",
        }
        return {
            "results": [result],
            "usage": [u.model_dump(mode="json") for u in usage],
            "events": [event] if screened.quarantined else [],
        }

    async def negotiate(state: RoundInput) -> Json:
        final = await round_graph.ainvoke(state)
        result: RoundResult = final["result"]
        return {
            "results": [{**result, "usage": [], "events": []}],
            "usage": result["usage"],
            "events": result["events"],
        }

    async def collect(state: RunState) -> Json:
        request, tracks = _load(state)
        current: Any = [r for r in state["results"] if r["round"] == state["round"]]
        updated = apply_results(tracks, current, request)
        best = best_offer(updated, request)
        score = buyer_score(best.terms, request) if best else None
        scores = count_round(state["best_scores"], score, asked=any(r["asked"] for r in current))
        return {
            "round": state["round"],
            "tracks": [t.model_dump(mode="json") for t in updated],
            "best_scores": scores,
        }

    async def coordinate(state: RunState) -> Json:
        stop = stop_reason(state, deps.max_cost_usd)
        if stop:
            return {"stop": stop}
        request, tracks = _load(state)
        round_ = state["round"] + 1
        views = build_views(tracks, request, round_, state["max_rounds"], {})
        strategies, usage = await deps.strategist.plan(views, state.get("rejection_reason"))
        return {
            "stop": None,
            "round": round_,
            "strategies": strategies,
            "usage": [u.model_dump(mode="json") for u in usage],
        }

    def next_step(state: RunState) -> str | list[Send]:
        request, tracks = _load(state)
        if state.get("stop"):
            return "approve" if best_offer(tracks, request) else "learn"
        return _round_sends(state, request, tracks)

    async def approve(state: RunState) -> Json:
        decision = Decision.model_validate(interrupt(_proposal(state)))
        if decision.approved:
            return {"rejection_reason": None}
        request, tracks = _load(state)
        reason = redact_amounts(
            decision.reason or "no reason given", [request.budget_total, request.unit_cap]
        )
        reopened = [
            t.model_copy(update={"status": "active"}) if t.status == "candidate" else t for t in tracks
        ]
        return {
            "rejections": state["rejections"] + 1,
            "rejection_reason": reason,
            "max_rounds": state["round"] + EXTRA_ROUNDS,
            "best_scores": state["best_scores"][-1:],
            "stop": None,
            "tracks": [t.model_dump(mode="json") for t in reopened],
            "events": [
                {"kind": "rejected", "supplier_id": "", "round": state["round"], "detail": reason},
            ],
        }

    def after_approval(state: RunState) -> str:
        if state.get("rejection_reason") is None:
            return "order"
        return "coordinate" if state["rejections"] <= MAX_REJECTIONS else "learn"

    async def order(state: RunState) -> Json:
        request, tracks = _load(state)
        offer = best_offer(tracks, request)
        if offer is None:
            raise RuntimeError("approved without an offer")
        confirmation = await deps.gateway.place_order(
            OrderRequest(
                run_id=state["run_id"],
                supplier_id=offer.supplier_id,
                terms=offer.terms,
                quantity=request.quantity,
            )
        )
        return {"order": confirmation.model_dump(mode="json")}

    async def learn(state: RunState) -> Json:
        """Before the report, because a run with an outcome counts as finished and is not resumed."""
        if deps.memory and state.get("tracks"):
            _, tracks = _load(state)
            ordered_from = (state.get("order") or {}).get("supplier_id")
            today = date.today().isoformat()
            await deps.memory.add(lessons(state["run_id"], today, tracks, ordered_from))
        return {}

    async def report(state: RunState) -> Json:
        if state.get("order"):
            return {"outcome": "ordered", "reason": "Approved by the buyer."}
        if state["questions"]:
            return {"outcome": "no_deal", "reason": f"Still unclear: {' '.join(state['questions'])}"}
        if state["rejections"] > MAX_REJECTIONS:
            return {"outcome": "no_deal", "reason": f"The proposal was rejected {state['rejections']} times."}
        request, tracks = _load(state)
        return {"outcome": "no_deal", "reason": no_deal_reason(tracks, request)}

    graph = StateGraph(RunState)
    graph.add_node("intake", intake)
    graph.add_node("ask_user", ask_user)
    graph.add_node("quote", quote, input_schema=QuoteInput)
    graph.add_node("negotiate", negotiate, input_schema=RoundInput)
    graph.add_node("collect", collect)
    graph.add_node("coordinate", coordinate)
    graph.add_node("approve", approve)
    graph.add_node("order", order)
    graph.add_node("recall", recall_notes)
    graph.add_node("learn", learn)
    graph.add_node("report", report)
    graph.add_edge(START, "intake")
    graph.add_conditional_edges("intake", after_intake, ["recall", "ask_user", "report"])
    graph.add_conditional_edges("recall", lambda s: _round_sends(s, *_load(s)), ["quote"])
    graph.add_edge("ask_user", "intake")
    graph.add_edge("quote", "collect")
    graph.add_edge("negotiate", "collect")
    graph.add_edge("collect", "coordinate")
    graph.add_conditional_edges("coordinate", next_step, ["quote", "negotiate", "approve", "learn"])
    graph.add_conditional_edges("approve", after_approval, ["order", "coordinate", "learn"])
    graph.add_edge("order", "learn")
    graph.add_edge("learn", "report")
    graph.add_edge("report", END)
    return graph.compile(checkpointer=checkpointer).with_config(recursion_limit=_MAX_STEPS)


def _load(state: RunState) -> tuple[Request, list[SupplierTrack]]:
    return Request.model_validate(state["request"]), [
        SupplierTrack.model_validate(t) for t in state["tracks"]
    ]


def _round_sends(state: RunState, request: Request, tracks: list[SupplierTrack]) -> list[Send]:
    """One parallel branch per active supplier. A supplier that has not quoted yet is asked again."""
    views = build_views(
        tracks,
        request,
        state["round"],
        state["max_rounds"],
        state.get("strategies") or {},
        state.get("rejection_reason"),
        state.get("notes"),
    )
    sends = []
    for track in (t for t in tracks if t.status == "active"):
        base = {"run_id": state["run_id"], "supplier_id": track.supplier_id, "round": state["round"]}
        if track.standing is None:
            sends.append(Send("quote", base | {"request": state["request"]}))
            continue
        check = CheckContext(
            request=request,
            supplier_standing=track.standing,
            competing=competing_terms(tracks, track.supplier_id),
            supplier_names=[t.supplier_id for t in tracks if t.supplier_id != track.supplier_id],
            target_price=views[track.supplier_id].target_price,
            rounds_left=views[track.supplier_id].rounds_left,
            earlier=[exchange.terms for exchange in track.history],
        )
        view = views[track.supplier_id].model_dump(mode="json")
        sends.append(Send("negotiate", base | {"view": view, "check": check.model_dump(mode="json")}))
    return sends


def _proposal(state: RunState) -> Json:
    request, tracks = _load(state)
    offer, *alternatives = [o.model_dump(mode="json") for o in ranked_offers(tracks, request)]
    return {"offer": offer, "alternatives": alternatives, "reason": state["stop"]}
