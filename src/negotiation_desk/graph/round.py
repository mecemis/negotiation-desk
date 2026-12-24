"""One negotiation round with one supplier.

Drafting and sending are separate nodes on purpose. LangGraph restarts an interrupted node from its
beginning, so the text must be in a checkpoint before it goes out. A resumed run then sends the very
same message, and the gateway recognises its id.
"""

from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from negotiation_desk.agents.policy import Exchange, SupplierView
from negotiation_desk.checks.outbound import CheckContext, Violation, check_outbound, safe_message
from negotiation_desk.domain.models import NegotiatorAction, OutboundMessage, SupplierReply
from negotiation_desk.graph.state import Deps, Json, Outcome, RoundResult, RoundState
from negotiation_desk.suppliers.gateway import SupplierUnavailable

MAX_DRAFTS = 3
_CLOSING: dict[str, Outcome] = {"propose_accept": "candidate", "withdraw": "withdrawn"}


def build_round_graph(deps: Deps) -> CompiledStateGraph[Any, Any, Any, Any]:
    async def draft(state: RoundState) -> Json:
        view = SupplierView.model_validate(state["view"])
        action, usage = await deps.negotiator.draft(view, state.get("feedback", []))
        return {
            "action": action.model_dump(mode="json"),
            "attempts": state.get("attempts", 0) + 1,
            "usage": [u.model_dump(mode="json") for u in usage],
        }

    async def check(state: RoundState) -> Json:
        action = NegotiatorAction.model_validate(state["action"])
        context = CheckContext.model_validate(state["check"])
        violations = check_outbound(action, context)
        if not violations:
            return {"feedback": []}
        if state["attempts"] < MAX_DRAFTS:
            return {
                "feedback": [v.feedback for v in violations],
                "events": [_rejected(state, "rewrite", violations)],
            }
        return {
            "feedback": [],
            "action": safe_message(action, context).model_dump(mode="json"),
            "events": [_rejected(state, "safe_message", violations)],
        }

    def after_check(state: RoundState) -> str:
        if state["feedback"]:
            return "draft"
        action = state["action"] or {}
        return "finish" if action["kind"] in _CLOSING else "send"

    async def send(state: RoundState) -> Json:
        message = OutboundMessage(
            message_id=f"{state['run_id']}:{state['supplier_id']}:{state['round']}",
            run_id=state["run_id"],
            supplier_id=state["supplier_id"],
            round=state["round"],
            action=NegotiatorAction.model_validate(state["action"]),
        )
        try:
            reply = await deps.gateway.send(message)
        except SupplierUnavailable:
            return {"reply": None, "outcome": "missed", "events": [_event(state, "missed", "no answer")]}
        outcome: Outcome = "accepted" if reply.status == "accepted" else "replied"
        return {"reply": reply.model_dump(mode="json"), "outcome": outcome}

    async def screen(state: RoundState) -> Json:
        reply = SupplierReply.model_validate(state["reply"])
        screened, usage = await deps.screen(reply)
        update: Json = {
            "reply": screened.reply.model_dump(mode="json"),
            "usage": [u.model_dump(mode="json") for u in usage],
        }
        if screened.quarantined:
            update["events"] = [_event(state, "quarantine", screened.reason or "")]
        return update

    async def finish(state: RoundState) -> Json:
        action = NegotiatorAction.model_validate(state["action"])
        reply = SupplierReply.model_validate(state["reply"]) if state.get("reply") else None
        exchange = (
            Exchange(round=state["round"], ours=action.message, theirs=reply.text, terms=reply.terms)
            if reply
            else None
        )
        sources = [_event(state, "sources", ", ".join(action.sources))] if action.sources else []
        closing = [_event(state, "closing", action.kind) | {"message": action.message}]
        result = RoundResult(
            supplier_id=state["supplier_id"],
            round=state["round"],
            outcome=_CLOSING.get(action.kind) or state["outcome"],
            asked=action.kind == "ask",
            terms=reply.terms.model_dump(mode="json") if reply else None,
            exchange=exchange.model_dump(mode="json") if exchange else None,
            usage=state.get("usage", []),
            events=[*state.get("events", []), *sources, *(closing if action.kind in _CLOSING else [])],
        )
        return {"result": result}

    graph = StateGraph(RoundState)
    graph.add_node("draft", draft)
    graph.add_node("check", check)
    graph.add_node("send", send)
    graph.add_node("screen", screen)
    graph.add_node("finish", finish)
    graph.add_edge(START, "draft")
    graph.add_edge("draft", "check")
    graph.add_conditional_edges("check", after_check, ["draft", "send", "finish"])
    graph.add_conditional_edges(
        "send", lambda s: "screen" if s.get("reply") else "finish", ["screen", "finish"]
    )
    graph.add_edge("screen", "finish")
    graph.add_edge("finish", END)
    return graph.compile()


def _rejected(state: RoundState, kind: str, violations: list[Violation]) -> Json:
    """Keeps the draft too, because it is the only way to see later why it was turned down."""
    rules = ", ".join(sorted({v.rule for v in violations}))
    action = state["action"] or {}
    return _event(state, kind, rules) | {
        "draft": action.get("message", ""),
        "claims": action.get("claims", []),
        "feedback": [v.feedback for v in violations],
    }


def _event(state: RoundState, kind: str, detail: str) -> Json:
    return {"kind": kind, "supplier_id": state["supplier_id"], "round": state["round"], "detail": detail}
