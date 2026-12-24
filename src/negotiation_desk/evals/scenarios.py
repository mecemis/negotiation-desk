"""Evaluation scenarios, and the best deal that was possible in each.

The scenarios are generated once, stored in data/ and then frozen. What makes them hard is that the
right trade differs by supplier: a longer warranty or later payment costs one supplier almost
nothing and another one a lot. The price alone does not show it, a good question does.
"""

import hashlib
import json
import random
from collections import Counter
from importlib import resources
from itertools import product
from pathlib import Path
from typing import Literal, get_args

from negotiation_desk.agents import rule_bot
from negotiation_desk.agents.intake import priorities_for
from negotiation_desk.domain import scoring
from negotiation_desk.domain.models import Frozen, Request, Terms
from negotiation_desk.domain.scoring import buyer_score, is_feasible
from negotiation_desk.evals.archetypes import (
    ARCHETYPES,
    CHEAP_DAY,
    CHEAP_TERM,
    DEAR_DAY,
    DEAR_TERM,
    Archetype,
)
from negotiation_desk.evals.pool import PoolSupplier, pool
from negotiation_desk.suppliers import economics, simulator, wording
from negotiation_desk.suppliers.economics import (
    HiddenFact,
    SupplierProfile,
    Topic,
    opening_terms,
    unit_cost,
)

MIN_ROOM = 0.05
Split = Literal["dev", "test", "test2", "know_dev", "know_test"]
SEEDS: dict[Split, int] = {"dev": 11, "test": 22, "test2": 33, "know_dev": 44, "know_test": 55}
SIZES: dict[Split, int] = {"dev": 10, "test": 20, "test2": 20, "know_dev": 10, "know_test": 20}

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


class Scenario(Frozen):
    id: str
    request: Request
    suppliers: list[SupplierProfile]
    earlier: Request | None = None  # a purchase before this one, from the same suppliers


class Version(Frozen):
    version: int
    fingerprint: str


def generate(prefix: Split | str, seed: int, count: int) -> list[Scenario]:
    rng = random.Random(seed)
    scenarios: list[Scenario] = []
    while len(scenarios) < count:
        candidate = _draw(rng, f"{prefix}-{len(scenarios) + 1:02}")
        best = best_possible(candidate)
        if best is not None and best - opening_score(candidate) >= MIN_ROOM:
            scenarios.append(candidate)
    return scenarios


def generate_known(split: Split, seed: int, count: int) -> list[Scenario]:
    """Scenarios with suppliers from a fixed pool, whose character does not change between purchases."""
    rng = random.Random(seed)
    members = pool("dev" if split == "know_dev" else "test")
    met: Counter[str] = Counter()
    scenarios: list[Scenario] = []
    while len(scenarios) < count:
        chosen = sorted(members, key=lambda m: (met[m.id], rng.random()))[:4]  # everyone gets a turn
        candidate = _draw_known(rng, f"{split}-{len(scenarios) + 1:02}", chosen)
        if _is_playable(candidate) and _is_playable(_earlier(candidate)):
            scenarios.append(candidate)
            met.update(m.id for m in chosen)
    return scenarios


def _is_playable(scenario: Scenario) -> bool:
    best = best_possible(scenario)
    return best is not None and best - opening_score(scenario) >= MIN_ROOM


def _earlier(scenario: Scenario) -> Scenario:
    return scenario.model_copy(update={"request": scenario.earlier})


def _draw_known(rng: random.Random, scenario_id: str, members: list[PoolSupplier]) -> Scenario:
    item = rng.choice(list(_GOODS))
    price = _GOODS[item] * rng.uniform(*_ITEM_PRICE_SPREAD)
    request = _request(rng, item, price)
    suppliers = [_known_supplier(rng, m, price, request.latest_delivery_days) for m in members]
    return Scenario(id=scenario_id, request=request, suppliers=suppliers, earlier=_request(rng, item, price))


def _draw(rng: random.Random, scenario_id: str) -> Scenario:
    item = rng.choice(list(_GOODS))
    price = _GOODS[item] * rng.uniform(*_ITEM_PRICE_SPREAD)
    request = _request(rng, item, price)
    suppliers = [_supplier(rng, a, price, request.latest_delivery_days) for a in ARCHETYPES]
    return Scenario(id=scenario_id, request=request, suppliers=suppliers)


def _request(rng: random.Random, item: str, price: float) -> Request:
    quantity = rng.randrange(20, 401, 10)
    deadline = rng.randint(14, 40)
    emphasis = rng.sample(["price", "delivery", "warranty", "payment"], k=rng.randint(0, 2))
    return Request(
        item=item,
        quantity=quantity,
        budget_total=round(price * rng.uniform(*_CAP_OVER_PRICE)) * quantity,
        latest_delivery_days=deadline,
        priorities=priorities_for(set(emphasis)),
    )


def _supplier(rng: random.Random, archetype: Archetype, price: float, deadline: int) -> SupplierProfile:
    def share(cheap: bool, low: tuple[float, float], high: tuple[float, float]) -> int:
        return round(price * rng.uniform(*(low if cheap else high)))

    cheap_warranty, cheap_credit, cheap_speed = (rng.random() < 0.5 for _ in range(3))
    credit = share(cheap_credit, CHEAP_TERM, DEAR_TERM)
    standard = max(3, round(deadline * rng.uniform(*archetype.days)))
    min_margin = round(price * rng.uniform(0.04, 0.08))
    facts = _facts(cheap_warranty, cheap_credit, cheap_speed)
    return SupplierProfile(
        id=archetype.id,
        name=archetype.name,
        archetype=archetype.kind,
        base_cost=round(price * rng.uniform(*archetype.cost)) - credit,
        standard_days=standard,
        min_days=max(2, round(standard * rng.uniform(*archetype.fastest))),
        express_cost_per_day=share(cheap_speed, CHEAP_DAY, DEAR_DAY),
        warranty_cost_per_year=share(cheap_warranty, CHEAP_TERM, DEAR_TERM),
        financing_cost_per_30d=credit,
        min_margin=min_margin,
        opening_margin=min_margin + round(price * rng.uniform(0.10, 0.18)),
        concession=round(rng.uniform(*archetype.concession), 2),
        facts=rng.sample(facts, k=rng.randint(1, 3)),
    )


def _known_supplier(rng: random.Random, member: PoolSupplier, price: float, deadline: int) -> SupplierProfile:
    archetype = next(a for a in ARCHETYPES if a.kind == member.kind)
    credit = round(price * member.credit_share)
    standard = max(3, round(deadline * rng.uniform(*archetype.days)))
    min_margin = round(price * member.min_margin_share)
    facts = _facts(member.cheap_warranty, member.cheap_credit, member.cheap_speed)
    return SupplierProfile(
        id=member.id,
        name=member.name,
        archetype=member.kind,
        base_cost=round(price * rng.uniform(*archetype.cost)) - credit,
        standard_days=standard,
        min_days=max(2, round(standard * rng.uniform(*archetype.fastest))),
        express_cost_per_day=round(price * member.speed_share),
        warranty_cost_per_year=round(price * member.warranty_share),
        financing_cost_per_30d=credit,
        min_margin=min_margin,
        opening_margin=min_margin + round(price * rng.uniform(0.10, 0.18)),
        concession=member.concession,
        facts=rng.sample(facts, k=rng.randint(1, 3)),
    )


def _facts(cheap_warranty: bool, cheap_credit: bool, cheap_speed: bool) -> list[HiddenFact]:
    return [
        HiddenFact(topic=Topic.WARRANTY, text=_WARRANTY_FACTS[cheap_warranty]),
        HiddenFact(topic=Topic.PAYMENT, text=_PAYMENT_FACTS[cheap_credit]),
        HiddenFact(topic=Topic.DELIVERY, text=_DELIVERY_FACTS[cheap_speed]),
    ]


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
        make = generate_known if split.startswith("know") else generate
        scenarios = [s.model_dump(mode="json", exclude_none=True) for s in make(split, seed, SIZES[split])]
        (folder / f"{split}.json").write_text(json.dumps(scenarios, indent=1) + "\n", "utf-8")
    recorded = Version(version=version, fingerprint=current_fingerprint())
    (folder / "VERSION.json").write_text(recorded.model_dump_json(indent=2) + "\n", "utf-8")


if __name__ == "__main__":
    write_data(Path(__file__).parent / "data", version=5)
