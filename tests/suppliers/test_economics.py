import pytest

from negotiation_desk.domain.models import Claim, NegotiatorAction, Terms
from negotiation_desk.suppliers.economics import (
    SupplierState,
    Topic,
    aspiration,
    decide,
    opening_terms,
    unit_cost,
)


def terms(price, days=15, warranty=24, payment=30) -> Terms:
    return Terms(unit_price=price, delivery_days=days, warranty_months=warranty, payment_days=payment)


def offer(price, claims=(), **kw) -> NegotiatorAction:
    return NegotiatorAction(kind="offer", message="Our offer.", terms=terms(price, **kw), claims=list(claims))


@pytest.fixture
def start(profile) -> SupplierState:
    return SupplierState(standing=opening_terms(profile))


def test_unit_cost_adds_every_term(profile):
    assert unit_cost(profile, terms(1)) == 85_300


def test_slower_delivery_than_standard_is_not_cheaper(profile):
    assert unit_cost(profile, terms(1, days=40)) == unit_cost(profile, terms(1, days=20))


def test_aspiration_halves_towards_the_floor(profile):
    assert [aspiration(profile, s) for s in (0, 1, 2)] == [20_000, 12_000, 8_000]


def test_opening_price(profile):
    assert opening_terms(profile) == Terms(
        unit_price=100_800, delivery_days=20, warranty_months=12, payment_days=30
    )


def test_accepts_exactly_at_aspiration(profile, start):
    decision = decide(profile, start, offer(97_300), None)
    assert decision.status == "accepted"
    assert decision.terms == terms(97_300)
    assert decision.state.standing == terms(97_300)


def test_counters_one_cent_below(profile, start):
    decision = decide(profile, start, offer(97_299), None)
    assert decision.status == "counter"
    assert decision.terms == terms(97_300)


def test_claim_speeds_up_concession(profile, start):
    claim = Claim(field="unit_price", value=91_000)
    assert decide(profile, start, offer(90_000), None).terms.unit_price == 97_300
    assert decide(profile, start, offer(90_000, [claim]), None).terms.unit_price == 93_300


def test_never_goes_below_the_floor(profile, start):
    state = start
    for _ in range(50):
        decision = decide(profile, state, offer(100), None)
        state = decision.state
        assert decision.terms.unit_price - unit_cost(profile, decision.terms) >= profile.min_margin


def test_counter_becomes_final_at_step_5(profile, start):
    state = start
    statuses = []
    for _ in range(5):
        decision = decide(profile, state, offer(100), None)
        state = decision.state
        statuses.append(decision.status)
    assert statuses == ["counter"] * 4 + ["final"]


def test_cannot_deliver_faster_than_min_days(profile, start):
    decision = decide(profile, start, offer(500_000, days=3), None)
    assert decision.status == "counter"
    assert decision.terms.delivery_days == 7


def test_question_reveals_only_the_matching_fact(profile, start):
    ask = NegotiatorAction(kind="ask", message="Is payment flexible?")
    decision = decide(profile, start, ask, Topic.PAYMENT)
    assert decision.status == "answer"
    assert decision.fact is not None
    assert decision.fact.topic is Topic.PAYMENT
    assert decision.state == start
    assert decide(profile, start, ask, Topic.STOCK).fact is None


def test_counter_never_asks_for_more_than_the_standing_offer_on_the_same_terms(profile, start):
    accepted = decide(profile, start, offer(97_300), None)
    lower = decide(profile, accepted.state, offer(90_000), None)
    assert lower.terms.unit_price < 97_300


def test_claim_that_does_not_beat_the_standing_offer_changes_nothing(profile, start):
    worse = [Claim(field="unit_price", value=120_000), Claim(field="warranty_months", value=12)]
    assert decide(profile, start, offer(90_000, worse), None).terms.unit_price == 97_300
