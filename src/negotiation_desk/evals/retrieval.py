"""Measures the search on its own: is a document about the subject among the first three?"""

import tempfile
from itertools import cycle
from pathlib import Path

from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.pool import Half, pool
from negotiation_desk.knowledge.notes import Document, NoteTopic, read_documents
from negotiation_desk.knowledge.store import Memory, SearchMode, open_memory

FIRST = 3
# Asked the way a buyer would, not in the words of the documents.
_QUESTIONS: dict[NoteTopic, tuple[str, ...]] = {
    "warranty": (
        "Is a longer guarantee expensive with them?",
        "What would three years of cover for broken units cost us?",
        "Can we get 36 months of warranty cheaply?",
        "Do they charge a lot to extend the warranty?",
    ),
    "payment": (
        "Can we settle the invoice later without a higher price?",
        "What does it cost us to pay after 60 days?",
        "Would they reward early payment?",
        "How expensive is supplier credit here?",
    ),
    "delivery": (
        "We need the goods a week earlier. What will that cost?",
        "Is a rush order expensive with them?",
        "Can they ship sooner at little extra cost?",
        "What do we pay for shorter lead times?",
    ),
    "bargaining": (
        "How far do they give way in negotiations?",
        "Is their opening quote far above what they accept in the end?",
        "How much discount did we get when we haggled?",
        "How low do they go after a few rounds?",
    ),
}


class Question(Frozen):
    supplier_id: str
    topic: NoteTopic
    text: str


class RetrievalResult(Frozen):
    mode: SearchMode
    questions: int
    hits: int  # a document about the subject is among the first three
    reciprocal_rank: float  # 1.0: it is always the first one


def load_documents(half: Half) -> list[Document]:
    members = {m.id for m in pool(half)}
    documents = read_documents("negotiation_desk.evals", "documents.json")
    return [d for d in documents if d.supplier_id in members]


def load_questions() -> list[Question]:
    documents = [*load_documents("dev"), *load_documents("test")]
    phrases = {topic: cycle(texts) for topic, texts in _QUESTIONS.items()}
    suppliers = dict.fromkeys(d.supplier_id for d in documents)
    return [Question(supplier_id=s, topic=t, text=next(phrases[t])) for s in suppliers for t in _QUESTIONS]


async def measure(mode: SearchMode, questions: list[Question], documents: list[Document]) -> RetrievalResult:
    with tempfile.TemporaryDirectory(prefix="desk-") as folder:
        async with open_memory(Path(folder) / "memory.sqlite", mode, strict=True) as memory:
            await memory.add([d.as_note() for d in documents])
            ranks = [await _rank(memory, q, documents) for q in questions]
    return RetrievalResult(
        mode=mode,
        questions=len(questions),
        hits=sum(rank is not None for rank in ranks),
        reciprocal_rank=sum(1 / rank for rank in ranks if rank) / len(questions),
    )


async def _rank(memory: Memory, question: Question, documents: list[Document]) -> int | None:
    wanted = {d.id for d in documents if (d.supplier_id, d.topic) == (question.supplier_id, question.topic)}
    found = await memory.search(question.supplier_id, question.text, limit=FIRST)
    return next((place for place, match in enumerate(found, start=1) if match.note.id in wanted), None)


def table(results: list[RetrievalResult]) -> str:
    lines = [f"{'search':<9}{'in first 3':>11}{'mean rank score':>17}"]
    for r in results:
        lines.append(f"{r.mode:<9}{r.hits / r.questions:>11.0%}{r.reciprocal_rank:>17.2f}")
    return "\n".join([*lines, f"{results[0].questions} questions, one supplier each"])
