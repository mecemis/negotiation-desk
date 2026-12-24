import asyncio

import httpx
import pytest

from negotiation_desk.knowledge.store import MemoryUnavailable, open_memory
from tests.note_fakes import MeaningByTheme, OllamaIsDown, note


@pytest.fixture
def path(tmp_path):
    return tmp_path / "memory.sqlite"


async def test_notes_survive_a_restart(path, notes):
    async with open_memory(path, "words") as memory:
        await memory.add(notes)
    async with open_memory(path, "words") as memory:
        assert {n.id for n in await memory.notes("corvus")} == {"c-1", "c-2", "c-3", "c-4"}


async def test_the_same_note_is_stored_once(path, notes):
    async with open_memory(path, "words") as memory:
        await memory.add(notes)
        await memory.add(notes)
        assert len(await memory.notes("corvus")) == 4


@pytest.mark.parametrize("mode", ["words", "meaning", "both"])
async def test_a_supplier_never_sees_the_notes_of_another(path, notes, mode):
    others = [note("x-1", "warranty costs 3%", supplier="corvus2"), note("y-1", "warranty", supplier="cor")]
    async with open_memory(path, mode, MeaningByTheme(), dims=3) as memory:
        await memory.add([*others, *notes])
        for supplier in ("corvus", "corvus2", "cor", "nobody"):
            found = await memory.search(supplier, "warranty", limit=10)
            assert {m.note.supplier_id for m in found} <= {supplier}
            assert {n.supplier_id for n in await memory.notes(supplier)} <= {supplier}


async def test_search_by_meaning_finds_other_words_for_the_same_thing(path, notes):
    async with open_memory(path, "meaning", MeaningByTheme(), dims=3) as memory:
        await memory.add(notes)
        assert (await memory.search("corvus", "guarantee", limit=1))[0].note.id == "c-1"


async def test_both_finds_by_words_and_by_meaning(path, notes):
    async with open_memory(path, "both", MeaningByTheme(), dims=3) as memory:
        await memory.add(notes)
        assert (await memory.search("corvus", "guarantee", limit=1))[0].note.id == "c-1"
        assert "c-3" in {m.note.id for m in await memory.search("corvus", "letterhead", limit=2)}


async def test_the_limit_holds(path, notes):
    async with open_memory(path, "words") as memory:
        await memory.add(notes)
        assert len(await memory.search("corvus", "corvus", limit=3)) == 3


async def test_a_large_archive_is_read_completely(path):
    async with open_memory(path, "words") as memory:
        await memory.add([note(f"n-{i}", f"note {i}") for i in range(250)])
        assert len(await memory.notes("corvus")) == 250


async def test_a_strict_memory_says_what_is_missing(path, notes):
    async with open_memory(path, "meaning", OllamaIsDown(), dims=3, strict=True) as memory:
        with pytest.raises(MemoryUnavailable, match="ollama pull bge-m3"):
            await memory.add(notes)


@pytest.mark.parametrize("error", [httpx.ReadError("closed"), httpx.RemoteProtocolError("no answer")])
async def test_a_connection_lost_during_a_request_counts_as_down(path, notes, error):
    async with open_memory(path, "meaning", MeaningByTheme(), dims=3) as memory:
        await memory.add(notes[:1])
    async with open_memory(path, "meaning", OllamaIsDown(error), dims=3) as memory:
        assert (await memory.search("corvus", "warranty", limit=1))[0].note.id == "c-1"
        await memory.add(notes[1:])
        assert len(await memory.notes("corvus")) == 4
        assert "ollama pull bge-m3" in memory.problem


async def test_without_ollama_notes_are_kept_and_found_by_words(path, notes):
    async with open_memory(path, "meaning", OllamaIsDown(), dims=3) as memory:
        await memory.add(notes)
        assert (await memory.search("corvus", "warranty", limit=1))[0].note.id == "c-1"
        assert "ollama pull bge-m3" in memory.problem


async def test_ollama_stopping_between_storing_and_searching(path, notes):
    async with open_memory(path, "meaning", MeaningByTheme(), dims=3) as memory:
        await memory.add(notes)
        assert memory.problem is None
    async with open_memory(path, "meaning", OllamaIsDown(), dims=3) as memory:
        assert (await memory.search("corvus", "warranty", limit=1))[0].note.id == "c-1"
        assert memory.problem


@pytest.mark.parametrize("before", [("meaning", OllamaIsDown()), ("words", None)])
async def test_notes_stored_without_ollama_are_found_by_meaning_later(path, notes, before):
    mode, embeddings = before
    async with open_memory(path, mode, embeddings, dims=3) as memory:
        await memory.add(notes)
    async with open_memory(path, "meaning", MeaningByTheme(), dims=3) as memory:
        assert (await memory.search("corvus", "guarantee", limit=1))[0].note.id == "c-1"
        assert len(await memory.notes("corvus")) == 4


async def test_closing_the_memory_leaves_no_task_behind(path, notes):
    before = asyncio.all_tasks()
    async with open_memory(path, "words") as memory:
        await memory.add(notes)
    assert asyncio.all_tasks() == before
