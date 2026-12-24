"""Suppliers the company has bought from before. Their character stays the same in every scenario."""

import random
from functools import cache
from typing import Literal

from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.archetypes import ARCHETYPES, CHEAP_DAY, CHEAP_TERM, DEAR_DAY, DEAR_TERM

Half = Literal["dev", "test"]
_SEEDS: dict[Half, int] = {"dev": 401, "test": 402}
_NAMES: dict[Half, tuple[str, ...]] = {
    "dev": (
        "Marlow Trade",
        "Norwick Supply",
        "Ostra Systems",
        "Pellworth Direct",
        "Quillon Office",
        "Ridgeway Business",
    ),
    "test": (
        "Halden Trade",
        "Brixham Office",
        "Calder Supply",
        "Dunmore Direct",
        "Elvas Systems",
        "Fjordline Business",
        "Garrick Trade",
        "Ibexo Logistics",
        "Jorvik Office",
        "Kesteven Supply",
        "Lindqvist Direct",
        "Tarnby Systems",
    ),
}


class PoolSupplier(Frozen):
    """Costs are shares of the unit price, because every scenario buys something else."""

    id: str
    name: str
    kind: str
    cheap_warranty: bool
    cheap_credit: bool
    cheap_speed: bool
    warranty_share: float  # one more year of warranty
    credit_share: float  # 30 more days to pay
    speed_share: float  # one day faster
    min_margin_share: float
    concession: float


@cache
def pool(half: Half) -> tuple[PoolSupplier, ...]:
    rng = random.Random(_SEEDS[half])
    names = _NAMES[half]

    def halves() -> list[bool]:
        """As many cheap as dear ones, in random order."""
        return rng.sample([i % 2 == 0 for i in range(len(names))], k=len(names))

    traits = zip(names, halves(), halves(), halves(), strict=True)
    return tuple(_member(rng, i, name, w, c, s) for i, (name, w, c, s) in enumerate(traits))


def _member(
    rng: random.Random, index: int, name: str, warranty: bool, credit: bool, speed: bool
) -> PoolSupplier:
    archetype = ARCHETYPES[index % len(ARCHETYPES)]

    def share(cheap: bool, low: tuple[float, float], high: tuple[float, float]) -> float:
        return round(rng.uniform(*(low if cheap else high)), 4)

    return PoolSupplier(
        id=name.split()[0].lower(),
        name=name,
        kind=archetype.kind,
        cheap_warranty=warranty,
        cheap_credit=credit,
        cheap_speed=speed,
        warranty_share=share(warranty, CHEAP_TERM, DEAR_TERM),
        credit_share=share(credit, CHEAP_TERM, DEAR_TERM),
        speed_share=share(speed, CHEAP_DAY, DEAR_DAY),
        min_margin_share=round(rng.uniform(0.04, 0.08), 4),
        concession=round(rng.uniform(*archetype.concession), 2),
    )
