import pytest

from negotiation_desk.agents.intake import IntakeDraft, read_request, to_request
from negotiation_desk.domain.models import Request
from tests.fakes import FakeLlm

DRAFT = IntakeDraft(
    item="laptops", quantity=200, budget_text="200.000 €", latest_delivery_days=21, emphasis=["warranty"]
)


def changed(**fields) -> IntakeDraft:
    return DRAFT.model_copy(update=fields)


@pytest.mark.parametrize(
    "budget", ["200.000 €", "€200,000", "200k EUR", "200000", "EUR 200 000", "200 bin euro"]
)
def test_budget_is_read_as_two_hundred_thousand(budget):
    request = to_request(changed(budget_text=budget))
    assert isinstance(request, Request)
    assert request.budget_total == 20_000_000


def test_budget_per_unit_is_multiplied_by_the_quantity():
    request = to_request(changed(budget_text="1.000 €", budget_is_per_unit=True))
    assert request.budget_total == 20_000_000


@pytest.mark.parametrize(
    ("field", "word"),
    [("latest_delivery_days", "deadline"), ("quantity", "many"), ("budget_text", "budget"), ("item", "buy")],
)
def test_missing_deadline_becomes_a_question(field, word):
    questions = to_request(changed(**{field: None}))
    assert len(questions) == 1
    assert word in questions[0]


def test_everything_missing_is_asked_at_once():
    empty = IntakeDraft(item=None, quantity=None, budget_text=None, latest_delivery_days=None, emphasis=[])
    assert len(to_request(empty)) == 4


@pytest.mark.parametrize("budget", ["$200,000", "200.000 TL", "200k USD", "₺200.000", "200,000 pounds"])
def test_dollar_budget_is_questioned(budget):
    questions = to_request(changed(budget_text=budget))
    assert len(questions) == 1
    assert "euro" in questions[0]


@pytest.mark.parametrize("fields", [{"quantity": 0}, {"latest_delivery_days": -1}, {"budget_text": "0.50 €"}])
def test_senseless_values_become_questions(fields):
    assert isinstance(to_request(changed(**fields)), list)


@pytest.mark.parametrize(
    ("emphasis", "expected"),
    [
        ([], (40, 20, 20, 20)),
        (["warranty"], (34, 16, 33, 16)),
        (["price"], (51, 16, 16, 16)),
        (["price", "delivery", "warranty", "payment"], (34, 22, 22, 22)),
        (["warranty", "warranty"], (34, 16, 33, 16)),
    ],
)
def test_priorities_always_sum_to_100(emphasis, expected):
    p = to_request(changed(emphasis=emphasis)).priorities
    values = (p.price, p.delivery, p.warranty, p.payment)
    assert sum(values) == 100
    assert values == pytest.approx(expected, abs=1)


def test_budget_is_removed_from_the_item():
    assert "200" not in to_request(changed(item="laptops for max 200.000 €")).item


async def test_read_request_returns_usage():
    request, usage = await read_request(FakeLlm(intake=DRAFT), "200 laptops ...")
    assert request.quantity == 200
    assert len(usage) == 1
