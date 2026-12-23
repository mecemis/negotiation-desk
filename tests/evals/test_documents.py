from collections import Counter, defaultdict

import pytest

from negotiation_desk.evals.pool import pool
from negotiation_desk.evals.retrieval import load_documents
from negotiation_desk.evals.write_documents import (
    assignments,
    demo_assignments,
    problem_with,
    without_label,
)
from negotiation_desk.knowledge.notes import Document, demo_documents

HALVES = {"dev": 60, "test": 120}
WARRANTY = Document(
    id="x-01", supplier_id="x", date="2026-01-01", kind="review", text="", topic="warranty", percent="14%"
)
GOOD = (
    "Yearly review of Xenon Trade. The team answers quickly and the paperwork is tidy. One thing to keep "
    "in mind: every additional year of warranty adds about 14% to the unit price, so plan for that early."
)


def by_supplier(documents):
    found = defaultdict(list)
    for d in documents:
        found[d.supplier_id].append(d)
    return found


@pytest.mark.parametrize(("half", "count"), HALVES.items())
def test_the_archive_has_the_agreed_shape(half, count):
    documents = assignments(half)
    assert len(documents) == count == len({d.id for d in documents})
    assert assignments(half) == documents, "drawn the same way every time"
    beside = sum(d.topic is None for d in documents)
    assert beside / count == pytest.approx(5 / 12)
    missing = {s.id for s in pool(half)} - set(by_supplier(documents))
    assert len(missing) == {"dev": 1, "test": 2}[half]


@pytest.mark.parametrize("half", HALVES)
def test_outdated_documents_are_wrong_and_half_of_them_are_corrected_later(half):
    members = {s.id: s for s in pool(half)}
    trait = {"warranty": "cheap_warranty", "payment": "cheap_credit", "delivery": "cheap_speed"}
    outcomes = Counter()
    for supplier, documents in by_supplier(assignments(half)).items():
        for old in (d for d in documents if d.state == "outdated"):
            limit = 0.7 if old.topic == "delivery" else 8
            looks_cheap = float(old.percent.rstrip("%")) < limit
            assert looks_cheap != getattr(members[supplier], trait[old.topic])
            newer = [d for d in documents if d.topic == old.topic and d.state == "current"]
            assert all(d.date > old.date for d in newer)
            outcomes["corrected" if newer else "misleading"] += 1
    assert (
        outcomes
        == {"dev": {"corrected": 1, "misleading": 1}, "test": {"corrected": 2, "misleading": 2}}[half]
    )


def test_every_demo_supplier_has_documents():
    assert Counter(d.supplier_id for d in demo_assignments()) == dict.fromkeys(
        ("atlas", "nordic", "vertex", "corvus"), 4
    )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (GOOD, None),
        (GOOD.replace("14%", "14 percent"), "percentages"),
        (GOOD.replace("tidy", "99% tidy"), "percentages"),
        (GOOD.replace("Xenon", "Another"), "named"),
        (GOOD.replace("tidy", "worth 300 EUR"), "money"),
        (GOOD.replace("warranty", "service"), "topic"),
        ("Xenon Trade: warranty 14%.", "words"),
    ],
)
def test_texts_are_checked_against_their_fact(text, reason):
    problem = problem_with(text, WARRANTY, "Xenon Trade")
    assert (problem is None) if reason is None else (reason in problem)


def test_the_label_of_the_assignment_is_removed():
    assert without_label("Good. Fact: for Atlas, it is 3%.") == "Good. For Atlas, it is 3%."


@pytest.mark.parametrize("half", HALVES)
def test_the_frozen_texts_still_say_what_code_drew(half):
    names = {m.id: m.name for m in pool(half)}
    frozen, drawn = load_documents(half), assignments(half)
    assert [d.model_copy(update={"text": ""}) for d in frozen] == [
        d.model_copy(update={"text": ""}) for d in drawn
    ]
    assert [problem_with(d.text, d, names[d.supplier_id]) for d in frozen] == [None] * len(frozen)


def test_the_demo_documents_fit_the_demo_suppliers():
    drawn = demo_assignments()
    assert [(d.id, d.percent) for d in demo_documents()] == [(d.id, d.percent) for d in drawn]
    assert not any("fact:" in d.text.lower() for d in demo_documents())
