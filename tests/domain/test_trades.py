import pytest

from negotiation_desk.domain.models import Priorities, Terms
from negotiation_desk.domain.scoring import buyer_score
from negotiation_desk.domain.trades import break_even_price, trade_values


def terms(price=90_000, days=18, warranty=12, payment=30) -> Terms:
    return Terms(unit_price=price, delivery_days=days, warranty_months=warranty, payment_days=payment)


def test_trade_values_follow_the_priorities(request_):
    # cap 1,000 EUR: one point of 50 for price is worth 0.4 * 1,000 / 50 = 8 EUR
    values = trade_values(request_)
    assert values.day_faster == 800
    assert values.year_of_warranty == 8_000
    assert values.month_to_pay == 4_000


@pytest.mark.parametrize(
    ("better", "field"),
    [
        (terms(days=17), "day_faster"),
        (terms(warranty=24), "year_of_warranty"),
        (terms(payment=60), "month_to_pay"),
    ],
)
def test_a_trade_at_its_value_leaves_the_score_unchanged(request_, better, field):
    paid = getattr(trade_values(request_), field)
    dearer = better.model_copy(update={"unit_price": better.unit_price + paid})
    assert buyer_score(dearer, request_) == pytest.approx(buyer_score(terms(), request_))
    assert break_even_price(better, terms(), request_) == dearer.unit_price


def test_break_even_price_is_lower_for_worse_terms(request_):
    assert break_even_price(terms(payment=0), terms(), request_) == 86_000


def test_no_break_even_price_when_any_allowed_price_is_better(request_):
    assert break_even_price(terms(warranty=36, payment=60), terms(price=99_000), request_) is None


def test_no_break_even_price_when_no_price_can_make_up_for_it(request_):
    assert break_even_price(terms(payment=0, days=20), terms(price=60_000, warranty=36), request_) is None


def test_nothing_can_be_priced_when_the_price_does_not_matter(request_):
    indifferent = request_.model_copy(
        update={"priorities": Priorities(price=0, delivery=40, warranty=40, payment=20)}
    )
    assert trade_values(indifferent) is None
    assert break_even_price(terms(payment=0), terms(), indifferent) is None
