import pytest
from pydantic import ValidationError

from negotiation_desk.domain.models import NegotiatorAction, Priorities, Request


def test_unit_cap_is_the_budget_per_unit(request_):
    assert request_.unit_cap == 100_000


def test_public_brief_has_no_budget(request_):
    brief = request_.public_brief().model_dump_json()
    assert "budget" not in brief
    assert "20000000" not in brief
    assert "100000" not in brief


def test_rejects_zero_quantity():
    with pytest.raises(ValidationError):
        Request(
            item="laptops",
            quantity=0,
            budget_total=1_000,
            latest_delivery_days=5,
            priorities=Priorities(price=40, delivery=20, warranty=20, payment=20),
        )


def test_rejects_priorities_not_summing_to_100():
    with pytest.raises(ValidationError, match="100"):
        Priorities(price=50, delivery=50, warranty=50, payment=0)


def test_offer_action_requires_terms():
    with pytest.raises(ValidationError, match="terms"):
        NegotiatorAction(kind="offer", message="Hello", terms=None)


def test_models_are_frozen(request_):
    with pytest.raises(ValidationError):
        request_.quantity = 5
