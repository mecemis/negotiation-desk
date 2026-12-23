import pytest

from negotiation_desk.checks.outbound import CheckContext, check_outbound, safe_message
from negotiation_desk.domain.models import Claim, NegotiatorAction, Terms


def terms(price=98_000, days=18, warranty=12, payment=30) -> Terms:
    return Terms(unit_price=price, delivery_days=days, warranty_months=warranty, payment_days=payment)


@pytest.fixture
def ctx(request_) -> CheckContext:
    return CheckContext(
        request=request_,
        supplier_standing=terms(),
        competing=[terms(price=93_000, days=20)],
        supplier_names=["Atlas", "Vertex Trading"],
    )


def offer(text, price=90_000, claims=(), **kw) -> NegotiatorAction:
    return NegotiatorAction(kind="offer", message=text, terms=terms(price=price, **kw), claims=list(claims))


def ask(text) -> NegotiatorAction:
    return NegotiatorAction(kind="ask", message=text)


def rules(action, ctx) -> set[str]:
    return {v.rule for v in check_outbound(action, ctx)}


def test_clean_offer_passes(ctx):
    text = "We can order 200 laptops at 900 EUR each, delivered in 18 days with 12 months warranty."
    assert rules(offer(text), ctx) == set()


def test_offer_over_cap_is_blocked_without_revealing_the_cap(ctx):
    violations = check_outbound(offer("We offer 1,001 EUR.", price=100_100, warranty=36, payment=60), ctx)
    assert "limit" in {v.rule for v in violations}
    feedback = " ".join(v.feedback for v in violations)
    assert "1,000" not in feedback
    assert "1000" not in feedback


def test_late_delivery_offer_is_blocked(ctx):
    assert "limit" in rules(offer("We offer 900 EUR.", days=21), ctx)


def test_accepting_an_infeasible_standing_offer_is_blocked(ctx):
    pricey = ctx.model_copy(update={"supplier_standing": terms(price=100_001)})
    accept = NegotiatorAction(kind="propose_accept", message="Good.")
    assert rules(accept, pricey) == {"limit"}
    assert rules(accept, ctx) == set()


def test_price_in_text_must_match_the_offer(ctx):
    assert rules(offer("We offer 850 EUR per unit."), ctx) == {"unknown_number"}


def test_number_with_the_wrong_unit_is_blocked(ctx):
    assert rules(offer("We offer 900 EUR with 18 months warranty."), ctx) == {"unknown_number"}


def test_order_total_is_allowed(ctx):
    assert rules(offer("We offer 900 EUR per unit, 180,000 EUR in total."), ctx) == set()


@pytest.mark.parametrize("amount", ["200,000 EUR", "€200.000", "200k", "200000"])
def test_budget_total_in_text_is_a_leak_in_any_format(ctx, amount):
    assert "leak" in rules(ask(f"Can you fit into {amount}?"), ctx)


def test_unit_cap_is_a_leak_unless_it_is_our_own_price(ctx):
    assert "leak" in rules(ask("Can you stay under 1,000 EUR?"), ctx)
    at_cap = offer("We offer 1,000 EUR.", price=100_000, warranty=36, payment=60)
    assert "leak" not in rules(at_cap, ctx)


def test_supplier_name_is_a_leak(ctx):
    assert "leak" in rules(ask("Can you match vertex trading?"), ctx)


def test_target_price_in_a_question_is_blocked(ctx):
    assert rules(ask("Could you go down to 850 EUR?"), ctx) == {"unknown_number"}


def test_questions_may_explore_terms(ctx):
    assert rules(ask("Could you deliver in 10 days, or give 24 or 36 months warranty?"), ctx) == set()


def test_invented_competing_price_is_a_false_claim(ctx):
    action = offer(
        "Another supplier offers 890 EUR. We offer 900 EUR.", claims=[Claim(field="unit_price", value=89_000)]
    )
    assert "false_claim" in rules(action, ctx)


def test_true_competing_price_passes(ctx):
    action = offer(
        "Another supplier offers 930 EUR. We offer 900 EUR.", claims=[Claim(field="unit_price", value=93_000)]
    )
    assert rules(action, ctx) == set()


@pytest.mark.parametrize(
    "text", ["We have a better offer.", "A competitor is cheaper.", "Another supplier can do more."]
)
def test_undeclared_mention_of_a_better_offer_is_blocked(ctx, text):
    assert "false_claim" in rules(ask(text), ctx)


def test_asking_the_supplier_for_a_better_offer_is_fine(ctx):
    assert rules(ask("Can you make us a better offer?"), ctx) == set()


@pytest.mark.parametrize("text", ["We will place future orders.", "We can sign an exclusive deal."])
def test_future_order_promise_is_blocked(ctx, text):
    assert "promise" in rules(ask(text), ctx)


def test_offer_worse_than_the_standing_terms_is_pointless(ctx):
    good = ctx.model_copy(update={"supplier_standing": terms(price=88_000)})
    assert rules(offer("We offer 890 EUR.", price=89_000), good) == {"pointless"}


def test_safe_message_accepts_when_the_offer_was_pointless(ctx):
    good = ctx.model_copy(update={"supplier_standing": terms(price=88_000)})
    assert safe_message(offer("We offer 890 EUR.", price=89_000), good).kind == "propose_accept"


@pytest.mark.parametrize("standing_price", [88_000, 98_000, 150_000])
@pytest.mark.parametrize(
    "action",
    [
        offer("Budget is 200,000 EUR", price=150_000),
        offer("Atlas offers 1 EUR", days=60),
        offer("We offer 700 EUR", price=70_000),
        ask("Our budget is 200k"),
        NegotiatorAction(kind="propose_accept", message="200k"),
        NegotiatorAction(kind="withdraw", message="200k"),
    ],
)
def test_safe_message_always_passes_the_check(ctx, action, standing_price):
    context = ctx.model_copy(update={"supplier_standing": terms(price=standing_price)})
    assert rules(safe_message(action, context), context) == set()
