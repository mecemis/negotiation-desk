"""Finds numbers in free text, whatever way people write them."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Unit = Literal["money", "days", "months", "percent"]

_NUMBER = re.compile(
    r"(?P<before>(?:€|\bEUR)\s*)?"
    r"(?P<number>\d{1,3}(?P<sep>[.,' \u00a0\u202f])\d{3}(?:(?P=sep)\d{3})*(?:[.,]\d{1,2})?(?!\d)"
    r"|\d+(?:[.,]\d+)?)"
    r"(?:\s?(?P<thousand>(?:k|bin|thousand)\b|tsd\b\.?|t(?=eur\b))|(?:\s?(?P<million>mio|mn|million|milyon)|(?P<m>m))\b)?"
    r"(?:[\s-]*(?P<after>€|EUR(?:OS?)?\b|days?\b|months?\b|years?\b|%|percent\b))?",
    re.IGNORECASE,
)
_CENTS = 100
_MONTHS_PER_YEAR = 12


@dataclass(frozen=True)
class FoundNumber:
    value: Decimal
    unit: Unit | None
    start: int
    end: int

    @property
    def cents(self) -> Decimal:
        return self.value * _CENTS


def _to_decimal(raw: str, separator: str | None) -> Decimal:
    if separator:
        head, tail = raw, ""
        if match := re.search(r"[.,]\d{1,2}$", raw):
            head, tail = raw[: match.start()], match.group()[1:]
        return Decimal(head.replace(separator, "") + (f".{tail}" if tail else ""))
    return Decimal(raw.replace(",", "."))


def _unit(before: str | None, after: str | None) -> Unit | None:
    if before:
        return "money"
    word = (after or "").lower()
    if word == "€" or word.startswith("eur"):
        return "money"
    if word.startswith("day"):
        return "days"
    if word.startswith(("month", "year")):
        return "months"
    if word in ("%", "percent"):
        return "percent"
    return None


def find_numbers(text: str) -> list[FoundNumber]:
    found = []
    for match in _NUMBER.finditer(text):
        value = _to_decimal(match["number"], match["sep"])
        if match["thousand"]:
            value *= 1_000
        if match["million"] or match["m"]:
            value *= 1_000_000
        if (match["after"] or "").lower().startswith("year"):
            value *= _MONTHS_PER_YEAR
        found.append(FoundNumber(value, _unit(match["before"], match["after"]), match.start(), match.end()))
    return found


def numbers_in(text: str) -> list[Decimal]:
    return [n.value for n in find_numbers(text)]


def parse_amount(text: str) -> int | None:
    """Reads one amount of money as cents. Returns None if there is none, or more than one."""
    found = find_numbers(text)
    if len(found) != 1 or found[0].unit not in ("money", None):
        return None
    cents = found[0].cents
    return int(cents) if cents > 0 and cents == int(cents) else None


def redact_amounts(text: str, amounts_cents: Iterable[int]) -> str:
    secret = set(amounts_cents)
    parts, position = [], 0
    for number in find_numbers(text):
        if number.unit in ("money", None) and number.cents in secret:
            parts += [text[position : number.start], "[amount]"]
            position = number.end
    return "".join([*parts, text[position:]])
