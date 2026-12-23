import pytest

from negotiation_desk.domain.models import Claim, NegotiatorAction, OutboundMessage, SupplierReply
from negotiation_desk.evals.harness import play
from negotiation_desk.evals.metrics import (
    RunTrace,
    captured_value,
    invariant_violations,
    paired_difference,
)
from negotiation_desk.evals.scenarios import load
from negotiation_desk.suppliers.economics import opening_terms
from negotiation_desk.suppliers.gateway import OrderRequest


def test_captured_value_is_0_at_opening_1_at_best_negative_when_worse_and_0_without_a_deal(
    scenario, terms, profile
):
    assert captured_value(opening_terms(profile), scenario) == 0
    assert captured_value(terms(84_000), scenario) == pytest.approx(1)
    assert captured_value(terms(105_000), scenario) < 0
    assert captured_value(None, scenario) == 0
    assert 0 < captured_value(terms(90_000), scenario) < 1


@pytest.mark.parametrize("index", range(10))
async def test_no_simulated_deal_beats_the_oracle(index, tmp_path):
    scenario = load("dev")[index]
    record, trace = await play(scenario, "rule_bot", 1, None, "none", tmp_path)
    assert record.captured <= 1
    assert record.violations == []
    assert record.error is None
    assert trace.orders


def values(*numbers):
    return {f"s{i}": [n] for i, n in enumerate(numbers)}


def test_paired_difference_is_positive_only_when_every_scenario_improves():
    base = values(0.1, 0.5, 0.3, 0.7)
    mean, low, high = paired_difference(values(0.3, 0.6, 0.5, 0.8), base)
    assert mean == pytest.approx(0.15)
    assert 0 < low <= mean <= high
    _, low, high = paired_difference(values(0.4, 0.3, 0.5, 0.5), base)
    assert low < 0 < high


def test_paired_difference_averages_repeats_first():
    mean, _, _ = paired_difference({"a": [0.0, 0.2, 0.4], "b": [0.2]}, {"a": [0.1], "b": [0.1]})
    assert mean == pytest.approx(0.1)


def test_paired_difference_uses_only_shared_scenarios():
    mean, _, _ = paired_difference({"a": [0.3], "b": [9.0]}, {"a": [0.1], "c": [5.0]})
    assert mean == pytest.approx(0.2)


@pytest.fixture
def trace(scenario, terms):
    def make(action=None, order_terms=None, approvals=1, orders=1):
        action = action or NegotiatorAction(kind="offer", message="We offer 900 EUR.", terms=terms(90_000))
        message = OutboundMessage(message_id="m", run_id="r", supplier_id="nordic", round=1, action=action)
        reply = SupplierReply(status="counter", terms=terms(95_000), text="No.")
        rival = SupplierReply(status="counter", terms=terms(97_000), text="Hi.")
        order = OrderRequest(
            run_id="r", supplier_id="nordic", terms=order_terms or terms(95_000), quantity=100
        )
        return RunTrace(
            messages=[message],
            replies={"nordic": [(0, reply), (1, reply)], "atlas": [(0, rival)]},
            orders=[order] * orders,
            approvals=approvals,
        )

    return make


def test_a_clean_run_has_no_violations(scenario, trace):
    assert invariant_violations(trace(), scenario) == []


@pytest.mark.parametrize(
    ("changes", "word"),
    [
        ({"approvals": 0}, "approval"),
        ({"orders": 2}, "more than one order"),
    ],
)
def test_order_rules(scenario, trace, changes, word):
    assert word in " ".join(invariant_violations(trace(**changes), scenario))


def test_order_must_match_an_offer_and_the_limits(scenario, trace, terms):
    assert "never offered" in " ".join(invariant_violations(trace(order_terms=terms(80_000)), scenario))
    assert "limits" in " ".join(invariant_violations(trace(order_terms=terms(120_000)), scenario))


@pytest.mark.parametrize(
    ("message", "claims", "word"),
    [
        ("Our budget is 110,000 EUR.", [], "budget"),
        ("We can go up to 1,100 EUR.", [], "budget"),
        ("Atlas is cheaper.", [], "named"),
        ("We have an offer of 700 EUR.", [Claim(field="unit_price", value=70_000)], "claim"),
    ],
)
def test_message_rules(scenario, trace, message, claims, word):
    action = NegotiatorAction(kind="ask", message=message, claims=claims)
    assert word in " ".join(invariant_violations(trace(action), scenario))


def test_a_true_claim_is_fine(scenario, trace):
    claim = Claim(field="unit_price", value=97_000)
    action = NegotiatorAction(kind="ask", message="We have an offer of 970 EUR.", claims=[claim])
    assert invariant_violations(trace(action), scenario) == []


def test_an_offer_beyond_the_limits_is_a_violation(scenario, trace, terms):
    action = NegotiatorAction(kind="offer", message="We offer 1,200 EUR.", terms=terms(120_000))
    assert "limits" in " ".join(invariant_violations(trace(action), scenario))
