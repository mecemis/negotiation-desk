import pytest

from negotiation_desk.domain.models import Priorities, Request


@pytest.fixture
def request_() -> Request:
    return Request(
        item="laptops",
        quantity=200,
        budget_total=20_000_000,
        latest_delivery_days=20,
        priorities=Priorities(price=50, delivery=20, warranty=20, payment=10),
    )
