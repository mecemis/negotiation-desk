"""Evaluation scenarios, and the best deal that was possible in each.

The scenarios are generated once, stored in data/ and then frozen. What makes them hard is that the
right trade differs by supplier: a longer warranty or later payment costs one supplier almost
nothing and another one a lot. The price alone does not show it, a good question does.
"""

import hashlib
import json
import random
from importlib import resources
from itertools import product
from pathlib import Path
from typing import Literal, get_args

from negotiation_desk.agents import rule_bot
from negotiation_desk.agents.intake import priorities_for
from negotiation_desk.domain import scoring
from negotiation_desk.domain.models import Frozen, Request, Terms
from negotiation_desk.domain.scoring import buyer_score, is_feasible
from negotiation_desk.suppliers import economics, simulator, wording
from negotiation_desk.suppliers.economics import (
    HiddenFact,
    SupplierProfile,
    Topic,
    opening_terms,
    unit_cost,
)

MIN_ROOM = 0.05
Split = Literal["dev", "test", "test2"]
SEEDS: dict[Split, int] = {"dev": 11, "test": 22, "test2": 33}
SIZES: dict[Split, int] = {"dev": 10, "test": 20, "test2": 20}

_GOODS = {
    "business laptops": 950_00,
    "27-inch monitors": 260_00,
    "office chairs": 310_00,
    "smartphones": 640_00,
    "tablets": 450_00,
    "standing desks": 520_00,
    "laser printers": 720_00,
    "wireless headsets": 130_00,
}
_ITEM_PRICE_SPREAD = (0.85, 1.15)
_CAP_OVER_PRICE = (1.02, 1.22)
_CHEAP_TERM = (0.01, 0.04)  # cost of a year of warranty or 30 days of credit, as a share of the price
_DEAR_TERM = (0.12, 0.17)
_CHEAP_DAY = (0.001, 0.004)
_DEAR_DAY = (0.010, 0.016)


class _Archetype(Frozen):
    id: str
    name: str
    kind: str
    cost: tuple[float, float]  # cost of the opening terms, as a share of the usual price
    days: tuple[float, float]  # standard delivery, as a share of the deadline
    fastest: tuple[float, float]  # fastest delivery, as a share of standard delivery
    concession: tuple[float, float]


_ARCHETYPES = [
    _Archetype(
        id="atlas",
        name="Atlas Trade",
        kind="cheap-slow",
        cost=(0.74, 0.79),
        days=(1.15, 1.6),
        fastest=(0.55, 0.75),
        concession=(0.3, 0.45),
    ),
    _Archetype(
        id="nordic",
        name="Nordic Supply",
        kind="flexible",
        cost=(0.80, 0.86),
        days=(0.7, 1.0),
        fastest=(0.4, 0.7),
        concession=(0.4, 0.55),
    ),
    _Archetype(
        id="vertex",
        name="Vertex Express",
        kind="fast-premium",
        cost=(0.88, 0.95),
        days=(0.25, 0.45),
        fastest=(0.4, 0.7),
        concession=(0.3, 0.45),
    ),
    _Archetype(
        id="corvus",
        name="Corvus Systems",
        kind="stubborn",
        cost=(0.80, 0.87),
        days=(0.6, 0.95),
        fastest=(0.5, 0.8),
        concession=(0.12, 0.2),
    ),
]


class Scenario(Frozen):
    id: str
    request: Request
    suppliers: list[SupplierProfile]


class Version(Frozen):
    version: int
    fingerprint: str


def generate(prefix: str, seed: int, count: int) -> list[Scenario]:
    rng = random.Random(seed)
    scenarios: list[Scenario] = []
    while len(scenarios) < count:
        candidate = _draw(rng, f"{prefix}-{len(scenarios) + 1:02}")
        best = best_possible(candidate)
        if best is not None and best - opening_score(candidate) >= MIN_ROOM:
            scenarios.append(candidate)
    return scenarios


def _draw(rng: random.Random, scenario_id: str) -> Scenario:
    item = rng.choice(list(_GOODS))
    price = _GOODS[item] * rng.uniform(*_ITEM_PRICE_SPREAD)
    quantity = rng.randrange(20, 401, 10)
    deadline = rng.randint(14, 40)
    emphasis = rng.sample(["price", "delivery", "warranty", "payment"], k=rng.randint(0, 2))
    request = Request(
        item=item,
        quantity=quantity,
        budget_total=round(price * rng.uniform(*_CAP_OVER_PRICE)) * quantity,
        latest_delivery_days=deadline,
        priorities=priorities_for(set(emphasis)),
    )
    suppliers = [_supplier(rng, a, price, deadline) for a in _ARCHETYPES]
    return Scenario(id=scenario_id, request=request, suppliers=suppliers)


def _supplier(rng: random.Random, archetype: _Archetype, price: float, deadline: int) -> SupplierProfile:
    def share(cheap: bool, low: tuple[float, float], high: tuple[float, float]) -> int:
        return round(price * rng.uniform(*(low if cheap else high)))

    cheap_warranty, cheap_credit, cheap_speed = (rng.random() < 0.5 for _ in range(3))
    credit = share(cheap_credit, _CHEAP_TERM, _DEAR_TERM)
    standard = max(3, round(deadline * rng.uniform(*archetype.days)))
    min_margin = round(price * rng.uniform(0.04, 0.08))
    facts = [
        HiddenFact(topic=Topic.WARRANTY, text=_WARRANTY_FACTS[cheap_warranty]),
        HiddenFact(topic=Topic.PAYMENT, text=_PAYMENT_FACTS[cheap_credit]),
        HiddenFact(topic=Topic.DELIVERY, text=_DELIVERY_FACTS[cheap_speed]),
    ]
    return SupplierProfile(
        id=archetype.id,
        name=archetype.name,
        archetype=archetype.kind,
        base_cost=round(price * rng.uniform(*archetype.cost)) - credit,
        standard_days=standard,
        min_days=max(2, round(standard * rng.uniform(*archetype.fastest))),
        express_cost_per_day=share(cheap_speed, _CHEAP_DAY, _DEAR_DAY),
        warranty_cost_per_year=share(cheap_warranty, _CHEAP_TERM, _DEAR_TERM),
        financing_cost_per_30d=credit,
        min_margin=min_margin,
        opening_margin=min_margin + round(price * rng.uniform(0.10, 0.18)),
        concession=round(rng.uniform(*archetype.concession), 2),
        facts=rng.sample(facts, k=rng.randint(1, 3)),
    )


_WARRANTY_FACTS = {
    True: "We have our own repair centre, so a longer warranty costs us very little.",
    False: "Repairs are done by an outside partner, so every extra year of warranty is expensive for us.",
}
_PAYMENT_FACTS = {
    True: "We are well financed, so waiting for the payment is no problem for us.",
    False: "Cash flow is tight for us this quarter, so early payment is worth a real discount.",
}
_DELIVERY_FACTS = {
    True: "The units are already in our warehouse, so faster delivery hardly costs us anything.",
    False: "The units ship from the factory, so every day of faster delivery is costly for us.",
}


def best_possible(scenario: Scenario) -> float | None:
    """The best score any supplier could still agree to: every term, at its lowest price."""
    scores = [
        buyer_score(terms, scenario.request)
        for profile in scenario.suppliers
        for terms in _floor_deals(profile, scenario.request.latest_delivery_days)
        if is_feasible(terms, scenario.request)
    ]
    return max(scores, default=None)


def _floor_deals(profile: SupplierProfile, deadline: int) -> list[Terms]:
    options = product(range(profile.min_days, deadline + 1), (12, 24, 36), (0, 30, 60))
    drafts = [
        Terms.model_validate(
            {"unit_price": 1, "delivery_days": days, "warranty_months": warranty, "payment_days": payment}
        )
        for days, warranty, payment in options
    ]
    return [d.model_copy(update={"unit_price": unit_cost(profile, d) + profile.min_margin}) for d in drafts]


def best_opening(scenario: Scenario) -> Terms | None:
    openings = [opening_terms(p) for p in scenario.suppliers]
    acceptable = [t for t in openings if is_feasible(t, scenario.request)]
    return max(acceptable, key=lambda t: buyer_score(t, scenario.request), default=None)


def opening_score(scenario: Scenario) -> float:
    opening = best_opening(scenario)
    return buyer_score(opening, scenario.request) if opening else 0.0


def load(split: Split) -> list[Scenario]:
    return [Scenario.model_validate(s) for s in json.loads(_data(f"{split}.json"))]


def recorded_version() -> Version:
    return Version.model_validate_json(_data("VERSION.json"))


def current_fingerprint() -> str:
    """Changes when anything changes that the results of the baseline depend on."""
    digest = hashlib.sha256()
    for split in get_args(Split):
        digest.update(_data(f"{split}.json").encode())
    for module in (scoring, economics, wording, simulator, rule_bot):
        digest.update(Path(str(module.__file__)).read_bytes())
    return digest.hexdigest()


def _data(name: str) -> str:
    return resources.files("negotiation_desk.evals").joinpath("data", name).read_text("utf-8")


def write_data(folder: Path, version: int) -> None:
    folder.mkdir(exist_ok=True)
    for split, seed in SEEDS.items():
        scenarios = [s.model_dump(mode="json") for s in generate(split, seed, SIZES[split])]
        (folder / f"{split}.json").write_text(json.dumps(scenarios, indent=1) + "\n", "utf-8")
    recorded = Version(version=version, fingerprint=current_fingerprint())
    (folder / "VERSION.json").write_text(recorded.model_dump_json(indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    write_data(Path(__file__).parent / "data", version=4)
