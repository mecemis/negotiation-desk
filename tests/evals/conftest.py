import pytest

from negotiation_desk.domain.models import Priorities, Request, Terms
from negotiation_desk.evals.scenarios import Scenario


@pytest.fixture
def scenario(profile) -> Scenario:
    request = Request(
        item="laptops",
        quantity=100,
        budget_total=11_000_000,
        latest_delivery_days=20,
        priorities=Priorities(price=100, delivery=0, warranty=0, payment=0),
    )
    return Scenario(id="t-1", request=request, suppliers=[profile])


@pytest.fixture
def terms():
    def make(price: int, **changes) -> Terms:
        base = Terms(unit_price=price, delivery_days=20, warranty_months=12, payment_days=0)
        return base.model_copy(update=changes)

    return make
