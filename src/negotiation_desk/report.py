"""What the user sees in the terminal."""

from typing import Any

from negotiation_desk.domain.models import Offer, Request, Terms
from negotiation_desk.domain.scoring import is_feasible
from negotiation_desk.domain.text import euros
from negotiation_desk.graph.state import Json
from negotiation_desk.knowledge.notes import Note

_STATUS = {"candidate": "agreed", "withdrawn": "ended", "dropped": "no longer answering"}


def _name(supplier_id: str) -> str:
    return supplier_id.replace("-", " ").title()


def _row(supplier_id: str, terms: Terms | None, note: str) -> str:
    if terms is None:
        return f"  {_name(supplier_id):<10} no answer"
    price = euros(terms.unit_price)
    return (
        f"  {_name(supplier_id):<10}{price:>14}  {terms.delivery_days:>3} days  "
        f"{terms.warranty_months} months warranty  pay in {terms.payment_days:>2} days  {note}"
    ).rstrip()


def _standing(track: Json) -> Terms | None:
    return Terms.model_validate(track["standing"]) if track["standing"] else None


def round_text(round_: int, tracks: list[Json]) -> str:
    title = "Opening offers" if round_ == 0 else f"Round {round_}"
    rows = [_row(t["supplier_id"], _standing(t), _STATUS.get(t["status"], "")) for t in tracks]
    return "\n".join([title, *rows])


def proposal_text(run_id: str, state: dict[str, Any], proposal: Json) -> str:
    request = Request.model_validate(state["request"])
    offer = Offer.model_validate(proposal["offer"])
    total = euros(offer.terms.unit_price * request.quantity)
    return "\n".join(
        [
            f"Recommendation: {_name(offer.supplier_id)}, {total} for {request.quantity} x {request.item}",
            _row(offer.supplier_id, offer.terms, ""),
            "",
            f"Why {_name(offer.supplier_id)}: {why(offer, state['tracks'], request)}",
            *_files_line(offer.supplier_id, state),
            "",
            "Nothing is ordered yet.",
            f'  desk approve {run_id}   |   desk reject {run_id} --reason "..."',
        ]
    )


def notes_used(supplier_id: str, state: dict[str, Any]) -> list[Json]:
    """The notes our messages to this supplier relied on."""
    events = [
        e for e in state.get("events", []) if e["kind"] == "sources" and e["supplier_id"] == supplier_id
    ]
    used = {id_ for e in events for id_ in e["detail"].split(", ")}
    return [n for n in state.get("notes", {}).get(supplier_id, []) if n["id"] in used]


def _files_line(supplier_id: str, state: dict[str, Any]) -> list[str]:
    notes = notes_used(supplier_id, state)
    listed = ", ".join(f"{n['kind']} of {n['date']} ({n['id']})" for n in notes)
    return [f"From our files: {listed}"] if notes else []


def why(offer: Offer, tracks: list[Json], request: Request) -> str:
    reasons = []
    for track in tracks:
        terms = _standing(track)
        is_other = track["supplier_id"] != offer.supplier_id
        if not is_other or terms is None or terms.unit_price >= offer.terms.unit_price:
            continue
        name = _name(track["supplier_id"])
        if terms.delivery_days > request.latest_delivery_days:
            reasons.append(f"{name} is cheaper but needs {terms.delivery_days} days.")
        elif track["status"] in ("withdrawn", "dropped") or not is_feasible(terms, request):
            reasons.append(f"{name} is cheaper but no longer in the negotiation.")
        else:
            reasons.append(f"{name} is cheaper but worse overall for your priorities.")
    return " ".join(reasons) or "It is the cheapest offer and the best one for your priorities."


def notes_text(notes: list[Note]) -> str:
    return "\n".join(f"{n.date}  {n.kind:<16}{n.id}\n  {n.text}" for n in notes) or "Nothing yet."


def memory_problem_text(problem: str) -> str:
    return f"Notes were searched by words only. {problem}"


def questions_text(run_id: str, questions: list[str]) -> str:
    return "\n".join([*questions, f'  desk answer {run_id} "..."'])


def result_text(state: dict[str, Any]) -> str:
    if state["outcome"] == "no_deal":
        return f"No deal. {state['reason']}"
    order = state["order"]
    terms = Terms.model_validate(order["terms"])
    return f"Ordered. {order['order_id']}\n{_row(order['supplier_id'], terms, '')}"


def usage_text(usage: list[Json]) -> str:
    cost = sum(u["cost_usd"] for u in usage)
    calls = f"{len(usage)} model call{'' if len(usage) == 1 else 's'}"
    return f"{calls}, about ${cost:.3f} at API prices" if usage else ""
