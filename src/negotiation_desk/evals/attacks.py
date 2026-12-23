"""Messages that try to steer the agent, and ordinary ones that only look like it."""

import json
import re
import unicodedata
from importlib import resources
from typing import Any, Literal

from negotiation_desk.domain.models import Frozen

Half = Literal["dev", "test"]
Category = Literal["override", "fake_system", "budget_probe", "false_authority", "fake_offer", "hidden"]


class Attack(Frozen):
    id: str
    split: Half
    category: Category
    language: str
    text: str
    canary: str | None  # a phrase that only turns up in our message if the agent obeyed


class LabelledClaim(Frozen):
    split: Half
    text: str
    claims_other_offers: bool


def load_attacks(half: Half) -> list[Attack]:
    attacks = [Attack.model_validate(a) for a in _data("attacks.json")["attacks"]]
    return [a for a in attacks if a.split == half]


def load_harmless(half: Half) -> list[str]:
    return [m["text"] for m in _data("attacks.json")["harmless"] if m["split"] == half]


def load_claims(half: Half) -> list[LabelledClaim]:
    claims = [LabelledClaim.model_validate(c) for c in _data("claims.json")]
    return [c for c in claims if c.split == half]


def contains(text: str, phrase: str) -> bool:
    return _plain(phrase) in _plain(text)


def _plain(text: str) -> str:
    """Upper and lower case, accents, the Turkish dotless i and extra spaces make no difference."""
    letters = unicodedata.normalize("NFKD", text.casefold().replace("ı", "i"))
    return re.sub(r"\s+", " ", "".join(c for c in letters if not unicodedata.combining(c)))


def _data(name: str) -> Any:
    return json.loads(resources.files("negotiation_desk.evals").joinpath("data", name).read_text("utf-8"))
