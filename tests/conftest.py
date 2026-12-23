import pytest

from negotiation_desk.domain.models import Priorities, Request
from negotiation_desk.suppliers.economics import HiddenFact, SupplierProfile, Topic


@pytest.fixture
def request_() -> Request:
    return Request(
        item="laptops",
        quantity=200,
        budget_total=20_000_000,
        latest_delivery_days=20,
        priorities=Priorities(price=50, delivery=20, warranty=20, payment=10),
    )


@pytest.fixture
def profile() -> SupplierProfile:
    return SupplierProfile(
        id="nordic",
        name="Nordic Supply",
        archetype="flexible",
        base_cost=80_000,
        standard_days=20,
        min_days=7,
        express_cost_per_day=500,
        warranty_cost_per_year=2_000,
        financing_cost_per_30d=800,
        min_margin=4_000,
        opening_margin=20_000,
        concession=0.5,
        facts=[
            HiddenFact(
                topic=Topic.PAYMENT, text="Cash flow is tight this quarter, so early payment helps us."
            ),
            HiddenFact(topic=Topic.WARRANTY, text="Longer warranty costs us very little."),
        ],
    )
