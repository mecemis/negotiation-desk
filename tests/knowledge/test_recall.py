import pytest

from negotiation_desk.evals.retrieval import load_documents
from negotiation_desk.knowledge.recall import MAX_NOTES, recall
from negotiation_desk.knowledge.store import open_memory
from tests.note_fakes import note


@pytest.fixture
def path(tmp_path):
    return tmp_path / "memory.sqlite"


async def recalled(path, notes, supplier="corvus"):
    async with open_memory(path, "words") as memory:
        await memory.add(notes)
        return [n.id for n in await recall(memory, supplier)]


async def test_one_note_per_subject_newest_first(path):
    notes = [
        note("w", "one more year of warranty adds 3% to the price", date="2025-02-01"),
        note("p", "more days to pay add 9% to the price", date="2026-02-01"),
        note("d", "every day of faster delivery adds 1% to the price", date="2025-08-01"),
        note("b", "came down 12% from its first price in earlier talks", date="2024-08-01"),
        note("x", "a new logo", date="2026-09-01"),
    ]
    assert await recalled(path, notes) == ["p", "d", "w", "b"]
    assert MAX_NOTES == 4


@pytest.mark.parametrize("dates", [("2023-05-01", "2026-05-01"), ("2026-05-01", "2023-05-01")])
async def test_of_two_notes_that_match_as_well_the_newer_one_wins(path, dates):
    text = "one more year of warranty adds {} to the price"
    notes = [note("a", text.format("14%"), date=dates[0]), note("b", text.format("3%"), date=dates[1])]
    assert (await recalled(path, notes))[0] == ("b" if dates[1] > dates[0] else "a")


async def test_a_newer_note_beside_the_point_does_not_win(path):
    notes = [
        note("w", "one more year of warranty adds 3% to the price", date="2023-02-01"),
        note("x", "the price list has a new layout", date="2026-09-01"),
    ]
    assert "w" in await recalled(path, notes)


async def test_nothing_known(path):
    assert await recalled(path, []) == []
    assert await recalled(path, [note("w", "warranty")], supplier="atlas") == []


async def test_most_notes_from_the_archive_are_to_the_point(path):
    documents = {d.id: d for d in load_documents("dev")}
    async with open_memory(path, "words") as memory:
        await memory.add([d.as_note() for d in documents.values()])
        suppliers = {d.supplier_id for d in documents.values()}
        found = [documents[n.id] for s in suppliers for n in await recall(memory, s)]
    assert sum(d.topic is not None for d in found) >= 0.9 * len(found) > 0
