from negotiation_desk.evals.retrieval import Question, load_questions, measure, table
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
    result = await measure("words", questions, DOCUMENTS)
    assert (result.questions, result.hits, result.reciprocal_rank) == (2, 1, 0.5)


async def test_the_table_names_every_mode():
    result = await measure("words", [Question(supplier_id="x", topic="warranty", text="warranty")], DOCUMENTS)
    assert "words" in table([result])
    assert "100%" in table([result])
