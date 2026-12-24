"""Picks what a negotiator gets to read about its supplier. Code asks the questions, not a model."""

from negotiation_desk.knowledge.notes import Note, NoteTopic
from negotiation_desk.knowledge.store import Memory

_QUERIES: dict[NoteTopic, str] = {
    "warranty": "The cost of one more year of warranty",
    "payment": "The cost of more days to pay, and whether early payment helps them",
    "delivery": "The cost of faster delivery",
    "bargaining": "How far the supplier came down from its first price in earlier talks",
}
MAX_NOTES = len(_QUERIES)
_AS_GOOD = 0.95  # matches this close to the best one are about the same thing, so the newest of them counts
_CANDIDATES = 5


async def recall(memory: Memory, supplier_id: str) -> list[Note]:
    """At most one note per subject, newest first."""
    found: dict[str, Note] = {}
    for query in _QUERIES.values():
        matches = await memory.search(supplier_id, query, _CANDIDATES)
        if matches:
            close = [m.note for m in matches if m.score >= _AS_GOOD * matches[0].score]
            newest = max(close, key=lambda n: n.date)
            found[newest.id] = newest
    return sorted(found.values(), key=lambda n: n.date, reverse=True)
