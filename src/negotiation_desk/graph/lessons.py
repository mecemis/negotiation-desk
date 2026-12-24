"""What a finished negotiation teaches about its suppliers. Written by code, in percent, without amounts."""

import re
from itertools import pairwise

from negotiation_desk.checks.numbers import find_numbers
from negotiation_desk.domain.models import Terms
from negotiation_desk.graph.coordinator import SupplierTrack
from negotiation_desk.knowledge.notes import Note, NoteTopic

KIND = "our own talks"
_MAX_QUOTE = 200
_QUOTE_MARKS = str.maketrans(dict.fromkeys('"\u201c\u201d\u201e\u00ab\u00bb', "'"))
_ABOUT: dict[NoteTopic, str] = {
    "warranty": r"warrant|guarantee|repair",
    "payment": r"\bpay|cash|financ|credit",
    "delivery": r"deliver|warehouse|\bship|factory|lead time",
}
_ENDINGS = {
    "candidate": "We agreed on terms, but we did not order.",
    "withdrawn": "We ended the talks.",
    "dropped": "They stopped answering.",
    "active": "There was no agreement before the last round.",
}


def lessons(run_id: str, today: str, tracks: list[SupplierTrack], ordered_from: str | None) -> list[Note]:
    """The ids depend on the run only, so a repeated step overwrites its notes instead of adding some."""
    return [
        Note(
            id=f"{run_id}-{track.supplier_id}-{topic}",
            supplier_id=track.supplier_id,
            date=today,
            kind=KIND,
            text=text,
        )
        for track in tracks
        if track.history
        for topic, text in _texts(track, track.supplier_id == ordered_from).items()
    ]


def _texts(track: SupplierTrack, ordered: bool) -> dict[NoteTopic, str]:
    name = track.supplier_id.replace("-", " ").title()
    texts: dict[NoteTopic, str] = {}
    for topic, pattern in _ABOUT.items():
        parts = [*_price_moves(track, topic), *_statements(track, pattern)]
        if parts:
            texts[topic] = f"{name}, {topic}. {' '.join(dict.fromkeys(parts))}"
    prices = [e.terms.unit_price for e in track.history]
    ending = "We ordered from them." if ordered else _ENDINGS[track.status]
    drop = _percent(prices[0], min(prices)).lstrip("-+")
    came_down = f"came down about {drop} from its first price, partly in return for other terms"
    if drop == "0%":
        came_down = "did not lower its first price"
    texts["bargaining"] = f"In earlier talks {name} {came_down}. {ending}"
    return texts


def _statements(track: SupplierTrack, pattern: str) -> list[str]:
    """Sentences about a term. Those with numbers are offers, and offers are out of date tomorrow.

    Quotation marks inside a sentence are replaced, so that a supplier cannot end its own quote.
    """
    sentences = [s for e in track.history for s in re.split(r"(?<=[.!?])\s+", e.theirs)]
    return [
        f'They said: "{s[:_MAX_QUOTE].translate(_QUOTE_MARKS)}"'
        for s in sentences
        if re.search(pattern, s, re.IGNORECASE) and not find_numbers(s)
    ]


def _price_moves(track: SupplierTrack, topic: NoteTopic) -> list[str]:
    moves = []
    for before, after in pairwise(e.terms for e in track.history):
        change = _only_change(before, after)
        if change and change[0] == topic:
            moved = _percent(before.unit_price, after.unit_price)
            moves.append(f"{change[1]} moved the price by {moved}, their concession in that round included.")
    return moves


def _only_change(before: Terms, after: Terms) -> tuple[NoteTopic, str] | None:
    """The term that changed, if it was the only one. Otherwise nobody can tell what cost what."""
    days = after.delivery_days - before.delivery_days
    warranty = after.warranty_months - before.warranty_months
    payment = after.payment_days - before.payment_days
    changes: list[tuple[NoteTopic, str]] = []
    if days:
        changes.append(("delivery", f"Delivery {abs(days)} days {'faster' if days < 0 else 'later'}"))
    if warranty:
        changes.append(("warranty", f"{_more(warranty)} months of warranty"))
    if payment:
        changes.append(("payment", f"{_more(payment)} days to pay"))
    return changes[0] if len(changes) == 1 else None


def _more(change: int) -> str:
    return f"{abs(change)} {'more' if change > 0 else 'fewer'}"


def _percent(before: int, after: int) -> str:
    return f"{100 * (after - before) / before:+.0f}%"
