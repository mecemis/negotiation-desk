"""What kinds of suppliers there are, and how much their terms cost them as a share of the price."""

from negotiation_desk.domain.models import Frozen

CHEAP_TERM = (0.01, 0.04)  # cost of a year of warranty or 30 days of credit, as a share of the price
DEAR_TERM = (0.12, 0.17)
CHEAP_DAY = (0.001, 0.004)
DEAR_DAY = (0.010, 0.016)


class Archetype(Frozen):
    id: str
    name: str
    kind: str
    cost: tuple[float, float]  # cost of the opening terms, as a share of the usual price
    days: tuple[float, float]  # standard delivery, as a share of the deadline
    fastest: tuple[float, float]  # fastest delivery, as a share of standard delivery
    concession: tuple[float, float]


ARCHETYPES = [
    Archetype(
        id="atlas",
        name="Atlas Trade",
        kind="cheap-slow",
        cost=(0.74, 0.79),
        days=(1.15, 1.6),
        fastest=(0.55, 0.75),
        concession=(0.3, 0.45),
    ),
    Archetype(
        id="nordic",
        name="Nordic Supply",
        kind="flexible",
        cost=(0.80, 0.86),
        days=(0.7, 1.0),
        fastest=(0.4, 0.7),
        concession=(0.4, 0.55),
    ),
    Archetype(
        id="vertex",
        name="Vertex Express",
        kind="fast-premium",
        cost=(0.88, 0.95),
        days=(0.25, 0.45),
        fastest=(0.4, 0.7),
        concession=(0.3, 0.45),
    ),
    Archetype(
        id="corvus",
        name="Corvus Systems",
        kind="stubborn",
        cost=(0.80, 0.87),
        days=(0.6, 0.95),
        fastest=(0.5, 0.8),
        concession=(0.12, 0.2),
    ),
]
