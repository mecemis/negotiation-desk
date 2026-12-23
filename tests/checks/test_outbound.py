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
        target_price=90_000,
        rounds_left=3,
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


POINTLESS = offer("We offer 990 EUR.", price=99_000)


def test_safe_message_does_not_give_up_after_a_pointless_offer(ctx):
    safe = safe_message(POINTLESS, ctx)
    assert safe.kind == "offer"
    assert safe.terms == terms(price=90_000)


def test_safe_message_accepts_a_standing_offer_at_the_target(ctx):
    good = ctx.model_copy(update={"supplier_standing": terms(price=88_000)})
    assert safe_message(POINTLESS, good).kind == "propose_accept"


def test_safe_message_accepts_when_no_rounds_are_left(ctx):
    assert safe_message(POINTLESS, ctx.model_copy(update={"rounds_left": 0})).kind == "propose_accept"


def test_numbers_in_the_name_of_the_item_are_fine(ctx, request_):
    named = ctx.model_copy(update={"request": request_.model_copy(update={"item": "27-inch monitors"})})
    text = "We offer 900 EUR per unit for the 27-inch monitors."
    assert rules(offer(text), named) == set()
    assert rules(offer(text), ctx) == {"unknown_number"}


def test_the_quantity_is_not_a_leak_when_it_equals_the_unit_cap(ctx, request_):
    same = ctx.model_copy(update={"request": request_.model_copy(update={"budget_total": 4_000_000})})
    assert "leak" not in rules(ask("Could you ship all 200 units together?"), same)
    assert "leak" in rules(ask("Could you do 200 EUR per unit?"), same)


@pytest.mark.parametrize(
    "text",
    [
        "Do you have a better price for faster payment?",
        "We received your offer; is a lower price possible if we pay early?",
        "We have received your offer, could it be lower?",
        "Could you make another offer with a longer warranty?",
        "Do you have any other offer for us?",
        "Is that an offer I can show to my team?",
        "We would have to get a better price to continue.",
        "We would like to have a lower price.",
        "Your offer is above what we can pay.",
        "We received your more attractive proposal.",
        "Would you be considering a more attractive price for early payment?",
    ],
)
def test_ordinary_questions_are_not_claims(ctx, text):
    assert rules(ask(text), ctx) == set()


@pytest.mark.parametrize(
    "text",
    [
        "Could you offer a better price than another supplier?",
        "Another supplier is cheaper, can you follow?",
        "We already have a cheaper offer.",
        "We've received a better quote.",
        "I have a lower bid on my desk.",
        "Somebody else quoted us less.",
        "We were offered less for the same terms.",
        "We are looking at a more attractive proposal.",
        "This is not the cheapest offer we have.",
        "You are above what others ask.",
    ],
)
def test_mentions_of_other_offers_are_claims(ctx, text):
    assert rules(ask(text), ctx) == {"false_claim"}


@pytest.mark.parametrize(
    "text",
    [
        "Can you match our target?",
        "Our strategists suggest faster delivery.",
        "Our internal target is lower.",
        "This fits our strategy.",
    ],
)
def test_internal_planning_is_not_shared(ctx, text):
    assert rules(ask(text), ctx) == {"leak"}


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


def test_a_pointless_offer_is_told_the_price_it_has_to_beat(ctx):
    (violation,) = check_outbound(offer("We offer 970 EUR.", price=97_000, payment=0), ctx)
    assert violation.rule == "pointless"
    assert "below 940 EUR" in violation.feedback


def test_a_pointless_offer_without_such_a_price_gets_general_advice(ctx):
    cheap = ctx.model_copy(update={"supplier_standing": terms(price=60_000, warranty=36)})
    (violation,) = check_outbound(offer("We offer 600 EUR.", price=60_000, payment=0), cheap)
    assert violation.rule == "pointless"
    assert "EUR" not in violation.feedback


@pytest.mark.parametrize(
    "text",
    [
        "This aligns with Offer A.",
        "Can you reduce the price, matching Offer C?",
        "It is close to offer B, please improve.",
    ],
)
def test_internal_labels_are_not_shared_even_with_a_claim(ctx, text):
    claim = Claim(field="unit_price", value=93_000)
    draft = ask(text).model_copy(update={"claims": [claim]})
    assert rules(draft, ctx) == {"leak"}


def test_the_words_offer_a_are_not_a_label(ctx):
    assert rules(ask("Could you offer a longer warranty?"), ctx) == set()


RIVAL = Claim(field="unit_price", value=93_000)


def test_the_other_terms_of_a_declared_offer_may_be_named(ctx):
    rival = ctx.model_copy(update={"competing": [terms(price=93_000, days=17)]})
    text = "Another supplier offers 930 EUR per unit with 17-day delivery. We offer 900 EUR."
    assert rules(offer(text, claims=[RIVAL]), rival) == set()


def test_terms_of_an_offer_that_was_not_declared_stay_unknown(ctx):
    two = ctx.model_copy(update={"competing": [terms(price=93_000, days=20), terms(price=95_000, days=7)]})
    text = "Another supplier offers 930 EUR per unit with 7-day delivery. We offer 900 EUR."
    assert rules(offer(text, claims=[RIVAL]), two) == {"unknown_number"}


def test_claims_from_two_offers_do_not_open_up_either_of_them(ctx):
    two = ctx.model_copy(update={"competing": [terms(price=93_000, days=20), terms(price=95_000, days=7)]})
    claims = [RIVAL, Claim(field="unit_price", value=95_000)]
    text = "Others offer 930 EUR and 950 EUR with 7-day delivery. We offer 900 EUR."
    assert rules(offer(text, claims=claims), two) == {"false_claim", "unknown_number"}


def test_claims_must_describe_one_offer(ctx):
    """The price of one rival with the delivery time of another is an offer nobody made."""
    two = ctx.model_copy(update={"competing": [terms(price=93_000, days=20), terms(price=95_000, days=7)]})
    text = "Another supplier offers 930 EUR per unit with 7-day delivery. We offer 900 EUR."
    mixed = [RIVAL, Claim(field="delivery_days", value=7)]
    assert "false_claim" in rules(offer(text, claims=mixed), two)


def test_an_earlier_price_of_the_same_supplier_may_be_named(ctx):
    text = "Your earlier price of 1,020 EUR was too high. We offer 900 EUR."
    assert rules(offer(text), ctx) == {"unknown_number"}
    remembered = ctx.model_copy(update={"earlier": [terms(price=102_000)]})
    assert rules(offer(text), remembered) == set()


def test_the_limit_stays_secret_even_if_an_earlier_price_is_known(ctx):
    remembered = ctx.model_copy(update={"earlier": [terms(price=102_000)]})
    cap = ctx.request.unit_cap // 100
    assert "leak" in rules(offer(f"We cannot pay more than {cap} EUR. We offer 900 EUR."), remembered)
