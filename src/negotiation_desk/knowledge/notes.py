"""Notes about suppliers. A document is a note that somebody else wrote."""

import json
from importlib import resources
from typing import Literal

from negotiation_desk.domain.models import Frozen

NoteTopic = Literal["warranty", "payment", "delivery", "bargaining"]


class Note(Frozen):
    id: str
    supplier_id: str
    date: str  # ISO, so notes sort by age
    kind: str
    text: str


class Document(Note):
    """The labels are for the evaluation only. Neither the search nor the agent sees them."""

    topic: NoteTopic | None = None  # None: nothing that helps in a negotiation
    state: Literal["current", "outdated"] | None = None
    percent: str | None = None

    def as_note(self) -> Note:
        return Note(**self.model_dump(include=set(Note.model_fields)))


def read_documents(package: str, name: str) -> list[Document]:
    raw = resources.files(package).joinpath("data", name).read_text("utf-8")
    return [Document.model_validate(d) for d in json.loads(raw)]


def demo_documents() -> list[Document]:
    return read_documents("negotiation_desk.suppliers", "documents.json")
