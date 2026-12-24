"""Keeps notes in LangGraph's store, one namespace per supplier."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

import httpx
import ollama
from langchain_core.embeddings import Embeddings
from langchain_ollama import OllamaEmbeddings
from langgraph.store.base import BaseStore, SearchItem
from langgraph.store.sqlite.aio import AsyncSqliteStore
from langgraph.store.sqlite.base import SqliteIndexConfig

from negotiation_desk.knowledge.notes import Note
from negotiation_desk.knowledge.search import Match, fuse, rank_by_words

SearchMode = Literal["words", "meaning", "both"]
EMBEDDING_MODEL = "bge-m3"
_PAGE = 100


class MemoryUnavailable(Exception):  # noqa: N818
    """The notes cannot be searched by meaning right now."""


class Memory:
    """Searches by meaning if it can. Without Ollama it searches by words, unless it is strict."""

    def __init__(self, store: BaseStore, mode: SearchMode, strict: bool = False) -> None:
        self._store = store
        self._mode = mode
        self._strict = strict
        self.problem: str | None = None  # why it searched by words although it should not

    def searching(self, mode: SearchMode) -> "Memory":
        """The same notes, searched in another way."""
        return Memory(self._store, mode, self._strict)

    async def add(self, notes: list[Note]) -> None:
        if self._mode == "words":
            return await self._put(notes, embedded=False)
        try:
            await self._put(notes, embedded=True)
        except MemoryUnavailable as error:
            self._fall_back(error)
            await self._put(notes, embedded=False)

    async def _put(self, notes: list[Note], embedded: bool) -> None:
        index: Literal[False] | None = None if embedded else False
        mark = {"embedded": "yes" if embedded else "no"}
        writes = (
            self._store.aput(_namespace(n.supplier_id), n.id, n.model_dump() | mark, index=index)
            for n in notes
        )
        with _explained():
            await asyncio.gather(*writes)  # together, so that the store embeds them in one go

    def _fall_back(self, error: MemoryUnavailable) -> None:
        if self._strict:
            raise error
        self.problem = str(error)

    async def notes(self, supplier_id: str) -> list[Note]:
        return await self._stored(supplier_id, _only(supplier_id))

    async def _stored(self, supplier_id: str, wanted: dict[str, str]) -> list[Note]:
        found: list[SearchItem] = []
        while True:
            page = await self._store.asearch(
                _namespace(supplier_id), filter=wanted, limit=_PAGE, offset=len(found)
            )
            found += page
            if len(page) < _PAGE:
                return [Note.model_validate(item.value) for item in found]

    async def search(self, supplier_id: str, query: str, limit: int) -> list[Match]:
        by_meaning = None
        if self._mode != "words":
            try:
                by_meaning = await self._by_meaning(supplier_id, query)
            except MemoryUnavailable as error:
                self._fall_back(error)
        if by_meaning is not None and self._mode == "meaning":
            return by_meaning[:limit]
        by_words = rank_by_words(query, await self.notes(supplier_id))
        return (fuse([by_words, by_meaning]) if by_meaning else by_words)[:limit]

    async def _by_meaning(self, supplier_id: str, query: str) -> list[Match]:
        waiting = await self._stored(supplier_id, _only(supplier_id) | {"embedded": "no"})
        await self._put(waiting, embedded=True)
        with _explained():
            found = await self._store.asearch(
                _namespace(supplier_id), query=query, filter=_only(supplier_id), limit=_PAGE
            )
        return [Match(note=Note.model_validate(item.value), score=item.score or 0) for item in found]


def _namespace(supplier_id: str) -> tuple[str, ...]:
    return ("supplier", supplier_id)


def _only(supplier_id: str) -> dict[str, str]:
    """The store matches namespaces by prefix, so "cor" alone would also find "corvus"."""
    return {"supplier_id": supplier_id}


@contextmanager
def _explained() -> Iterator[None]:
    try:
        yield
    except (ConnectionError, httpx.TransportError, ollama.ResponseError) as error:
        raise MemoryUnavailable(
            f"Search by meaning needs Ollama and its model: ollama pull {EMBEDDING_MODEL}"
        ) from error


@asynccontextmanager
async def open_memory(
    path: Path,
    mode: SearchMode = "meaning",
    embeddings: Embeddings | None = None,
    dims: int = 1024,
    strict: bool = False,
) -> AsyncIterator[Memory]:
    index: SqliteIndexConfig | None = None
    if mode != "words":
        model = embeddings or OllamaEmbeddings(model=EMBEDDING_MODEL, keep_alive=60)
        index = {"dims": dims, "embed": model, "fields": ["text"]}
    async with AsyncSqliteStore.from_conn_string(str(path), index=index) as store:
        await store.setup()
        try:
            yield Memory(store, mode, strict)
        finally:
            await _stop_worker(store)


async def _stop_worker(store: AsyncSqliteStore) -> None:
    """The store leaves its worker task running when it closes, and asyncio complains at exit."""
    worker = store._task
    if worker is not None:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
