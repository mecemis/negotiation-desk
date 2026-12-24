"""Versioned prompts, one Markdown file each."""

from functools import cache
from importlib import resources

from negotiation_desk.domain.models import Frozen

PROMPT_NAMES = (
    "intake",
    "negotiator",
    "strategist",
    "injection",
    "supplier_topic",
    "supplier_wording",
    "judge",
    "documents",
    "notes",
)


class Prompt(Frozen):
    name: str
    version: str
    text: str

    @property
    def label(self) -> str:
        return f"{self.name}@{self.version}"


@cache
def load_prompt(name: str) -> Prompt:
    raw = (
        resources.files("negotiation_desk.llm").joinpath("prompts", f"{name}.md").read_text(encoding="utf-8")
    )
    _, header, text = raw.split("---\n", 2)
    fields = dict(line.split(":", 1) for line in header.strip().splitlines())
    return Prompt(name=name, version=fields["version"].strip(), text=text.strip())
