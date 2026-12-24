"""Turns what LangGraph reports about its steps into the events the page shows.

The graph knows nothing about the page. Everything here is read from the start and the end of its steps.
"""

from collections.abc import Callable
from typing import Any

from langgraph.types import StateSnapshot

from negotiation_desk import runs
from negotiation_desk.checks.inbound import WITHHELD
from negotiation_desk.domain.models import Offer, Request, Terms
from negotiation_desk.domain.scoring import is_feasible
from negotiation_desk.evals.metrics import captured_value
from negotiation_desk.evals.scenarios import Scenario, best_opening, best_possible, opening_score
from negotiation_desk.graph.state import Json
from negotiation_desk.report import notes_used, why

MAX_DAYS = 365  # the best possible deal is searched day by day
STOPPED = "The run was interrupted. Everything up to here is saved."


class Translator:
    """Follows one run. It counts the model calls from where the last session left off."""

    def __init__(self, calls: int = 0, cost_usd: float = 0.0) -> None:
        self._calls = calls
        self._cost_usd = cost_usd
        self._inputs: dict[str, Any] = {}  # what each running step was given, because its end does not say

    def translate(self, part: Json) -> list[Json]:
        """One part of `stream_mode="tasks"`: a step that starts, or one that ends."""
        name = part["name"]
        if "input" in part:
            self._inputs[part["id"]] = part["input"]
            started = _STARTS.get(name)
            return started(part["input"]) if started else []
        given = self._inputs.pop(part["id"], {})
        result = part.get("result") or {}
        if part.get("error") or part.get("interrupts") or not result:
            return []
        ended = _ENDS.get(name)
        events = ended(given, result) if ended else []
        return [*events, *self._usage(name, result)]

    def _usage(self, name: str, result: Json) -> list[Json]:
        # "negotiate" repeats what its own steps have already reported.
        new = result.get("usage") if name != "negotiate" else None
        if not new:
            return []
        self._calls += len(new)
        self._cost_usd += sum(u["cost_usd"] for u in new)
        return [{"type": "usage", "calls": self._calls, "cost_usd": self._cost_usd}]


def settled(snapshot: StateSnapshot) -> list[Json]:
    """What the page shows once nothing is running: a question, a proposal, the result, or a stop."""
    state, waiting = snapshot.values, runs.waiting(snapshot)
    if state.get("outcome"):
        return [_finished(state)]
    if waiting is None:
        return [{"type": "stopped", "message": STOPPED, "resumable": True}]
    if "questions" in waiting:
        return [{"type": "question", "questions": waiting["questions"]}]
    return [_proposal(state, waiting)]


def _proposal(state: Json, waiting: Json) -> Json:
    request = Request.model_validate(state["request"])
    offer = Offer.model_validate(waiting["offer"])
    return {
        "type": "proposal",
        "offer": waiting["offer"],
        "alternatives": waiting["alternatives"],
        "stop": waiting["reason"],
        "total": offer.terms.unit_price * request.quantity,
        "why": why(offer, state["tracks"], request),
        "files": [n["id"] for n in notes_used(offer.supplier_id, state)],
    }


def _finished(state: Json) -> Json:
    order = state.get("order")
    final = Terms.model_validate(order["terms"]) if order else None
    return {
        "type": "finished",
        "outcome": state["outcome"],
        "reason": state["reason"],
        "order": order,
        **_possible(state.get("request"), final),
    }


def _possible(request: Json | None, final: Terms | None) -> Json:
    """The simulator knows every supplier's costs, so afterwards we can say how good the deal was."""
    if request is None or request["latest_delivery_days"] > MAX_DAYS:
        return {"captured": None, "opening": None}
    scenario = Scenario(id="run", request=Request.model_validate(request), suppliers=runs.default_profiles())
    best, opening = best_possible(scenario), best_opening(scenario)
    if best is None or best <= opening_score(scenario):
        return {"captured": None, "opening": None}
    return {
        "captured": captured_value(final, scenario),
        "opening": opening.model_dump(mode="json") if opening else None,
    }


def _on_draft(given: Json) -> list[Json]:
    return [_about(given, "writing") | {"attempt": given.get("attempts", 0) + 1}]


def _on_send(given: Json) -> list[Json]:
    action = given["action"]
    return [
        _about(given, "sent")
        | {"kind": action["kind"], "message": action["message"], "terms": action["terms"]}
        | {"sources": action["sources"]}
    ]


def _after_intake(_: Json, result: Json) -> list[Json]:
    if not result.get("request"):
        return []
    request = result["request"]
    names = [{"id": p.id, "name": p.name} for p in runs.default_profiles()]
    return [{"type": "request", **request, "suppliers": names}]


def _after_recall(_: Json, result: Json) -> list[Json]:
    problem = next((e["detail"] for e in result.get("events", [])), None)
    return [{"type": "notes", "notes": result["notes"], "problem": problem}] if result["notes"] else []


def _after_quote(_: Json, result: Json) -> list[Json]:
    quote = result["results"][0]
    if quote["outcome"] == "missed":
        return [_about(quote, "missed")]
    reason = next((e["detail"] for e in result.get("events", [])), None)
    return [_answer(quote, quote["exchange"]["theirs"], quote["terms"], reason, original=None)]


def _after_coordinate(_: Json, result: Json) -> list[Json]:
    return [] if result.get("stop") else [{"type": "round", "round": result["round"]}]


def _after_check(given: Json, result: Json) -> list[Json]:
    return [
        _about(given, "turned_down")
        | {"draft": e["draft"], "rules": e["detail"].split(", "), "feedback": e["feedback"]}
        | {"replaced": e["kind"] == "safe_message"}
        for e in result.get("events", [])
    ]


def _after_send(given: Json, result: Json) -> list[Json]:
    return [_about(given, "missed")] if result["outcome"] == "missed" else []


def _after_screen(given: Json, result: Json) -> list[Json]:
    reason = next((e["detail"] for e in result.get("events", [])), None)
    reply = result["reply"]
    return [_answer(given, reply["text"], reply["terms"], reason, original=given["reply"]["text"])]


def _after_finish(_: Json, result: Json) -> list[Json]:
    closed = result["result"]
    return [
        _about(closed, "closing") | {"kind": e["detail"], "message": e["message"]}
        for e in closed["events"]
        if e["kind"] == "closing"
    ]


def _after_collect(given: Json, result: Json) -> list[Json]:
    request = Request.model_validate(given["request"])
    offers = [
        {
            "supplier": t["supplier_id"],
            "status": t["status"],
            "terms": t["standing"],
            "ok": bool(t["standing"]) and is_feasible(Terms.model_validate(t["standing"]), request),
        }
        for t in result["tracks"]
    ]
    return [{"type": "offers", "round": result["round"], "offers": offers}]


def _answer(where: Json, text: str, terms: Json, withheld: str | None, original: str | None) -> Json:
    if withheld is None:
        return _about(where, "reply") | {"message": text, "terms": terms}
    return _about(where, "withheld") | {
        "reason": withheld,
        "terms": terms,
        "original": None if original == WITHHELD else original,
    }


def _about(step: Json, type_: str) -> Json:
    return {"type": type_, "supplier": step["supplier_id"], "round": step["round"]}


_STARTS: dict[str, Callable[[Json], list[Json]]] = {"draft": _on_draft, "send": _on_send}
_ENDS: dict[str, Callable[[Json, Json], list[Json]]] = {
    "intake": _after_intake,
    "recall": _after_recall,
    "quote": _after_quote,
    "coordinate": _after_coordinate,
    "check": _after_check,
    "send": _after_send,
    "screen": _after_screen,
    "finish": _after_finish,
    "collect": _after_collect,
}
