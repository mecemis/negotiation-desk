from negotiation_desk.evals.retrieval import (
    Question,
    archive,
    load_documents,
    load_questions,
    measure,
    measure_recall,
    recall_line,
    table,
)
from negotiation_desk.knowledge.notes import Document


def doc(id_, text, topic=None, supplier="x"):
    return Document(id=id_, supplier_id=supplier, date="2026-01-01", kind="review", text=text, topic=topic)


DOCUMENTS = [
    doc("x-1", "one more year of warranty adds 3%", "warranty"),
    doc("x-2", "the catalogue has a new layout"),
    doc("x-3", "waiting longer for the money adds 9%", "payment"),
]


def test_there_is_a_question_for_every_supplier_and_topic_with_documents():
    questions = load_questions()
    assert len(questions) == 60
    assert len({(q.supplier_id, q.topic) for q in questions}) == 60


def test_questions_do_not_repeat_the_sentence_of_the_documents():
    for q in load_questions():
        for phrase in ("one more year of warranty", "more days to pay", "faster delivery", "first price"):
            assert phrase not in q.text.lower()


async def test_hits_and_rank_are_counted():
    questions = [
        Question(supplier_id="x", topic="warranty", text="warranty costs"),
        Question(supplier_id="x", topic="payment", text="what about credit"),
    ]
    async with archive(DOCUMENTS, "words") as memory:
        result = await measure(memory, "words", questions, DOCUMENTS)
    assert (result.questions, result.hits, result.reciprocal_rank) == (2, 1, 0.5)


async def test_the_table_names_every_mode():
    questions = [Question(supplier_id="x", topic="warranty", text="warranty")]
    async with archive(DOCUMENTS, "words") as memory:
        result = await measure(memory, "words", questions, DOCUMENTS)
    assert "words" in table([result])
    assert "100%" in table([result])


async def test_recall_is_measured_by_what_the_notes_are_about():
    documents = load_documents("dev")
    async with archive(documents, "words") as memory:
        result = await measure_recall(memory, "dev")
    assert result.subjects == 20
    assert 15 <= result.current <= 19, "one subject has nothing but an outdated document"
    assert f"{result.current} of 20" in recall_line(result)
