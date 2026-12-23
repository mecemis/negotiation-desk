import pytest

from negotiation_desk.domain.models import Terms
from negotiation_desk.domain.scoring import buyer_score, is_feasible, target_price


def terms(price=80_000, days=15, warranty=24, payment=30) -> Terms:
    return Terms(unit_price=price, delivery_days=days, warranty_months=warranty, payment_days=payment)


def test_score_weights_each_term(request_):
    assert buyer_score(terms(), request_) == pytest.approx(0.45)


def test_score_stays_between_0_and_1(request_):
    assert buyer_score(terms(price=1, days=1, warranty=36, payment=60), request_) <= 1
    assert buyer_score(terms(price=900_000, days=90, warranty=12, payment=0), request_) == 0


def test_offer_one_cent_over_the_cap_is_infeasible(request_):
    assert is_feasible(terms(price=100_000), request_)
    assert not is_feasible(terms(price=100_001), request_)


def test_late_delivery_is_infeasible(request_):
    assert is_feasible(terms(days=20), request_)
    assert not is_feasible(terms(days=21), request_)


def test_target_never_reaches_the_cap(request_):
    assert target_price(request_, 1, None) == 75_000
    assert target_price(request_, 6, None) == 97_000
    assert target_price(request_, 9, None) == 97_000


def test_target_does_not_exceed_best_known_price(request_):
    assert target_price(request_, 6, 90_000) == 90_000


def test_target_is_in_whole_euros(request_):
    assert all(target_price(request_, r, 91_234) % 100 == 0 for r in range(1, 7))
