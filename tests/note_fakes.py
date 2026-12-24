from langchain_core.embeddings import Embeddings

from negotiation_desk.knowledge.notes import Note

_MEANINGS = (("warranty", "guarantee", "repair"), ("pay", "credit", "cash"), ("deliver", "ship", "rush"))


class MeaningByTheme(Embeddings):
    """Knows that a guarantee is a warranty, which a search by words does not."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.01 + sum(text.lower().count(w) for w in words) for words in _MEANINGS]


class OllamaIsDown(Embeddings):
    def __init__(self, error: Exception | None = None) -> None:
        self._error = error or ConnectionError("Failed to connect to Ollama")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise self._error

    def embed_query(self, text: str) -> list[float]:
        raise self._error


def note(id_: str, text: str, supplier: str = "corvus", date: str = "2026-03-01") -> Note:
    return Note(id=id_, supplier_id=supplier, date=date, kind="call note", text=text)
