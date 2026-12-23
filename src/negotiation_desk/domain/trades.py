"""What the buyer's terms are worth in money, so that offers can be compared by price."""

from negotiation_desk.domain.models import Frozen, Request, Terms
from negotiation_desk.domain.scoring import FULL_PRICE_SCORE_DISCOUNT, buyer_score, round_half_up


class TradeValues(Frozen):
    """Cents per unit the buyer could pay on top and be equally well off."""

    day_faster: int
    year_of_warranty: int
    month_to_pay: int


def trade_values(request: Request) -> TradeValues | None:
    """None if the price does not matter to the buyer, because then nothing can be priced."""
    weights = request.priorities
    if weights.price == 0:
        return None
    point = _cents_per_point(request)
    return TradeValues(
        day_faster=round_half_up(point * weights.delivery / request.latest_delivery_days),
        year_of_warranty=round_half_up(point * weights.warranty / 2),
        month_to_pay=round_half_up(point * weights.payment / 2),
    )


def break_even_price(terms: Terms, standing: Terms, request: Request) -> int | None:
    """The unit price at which these terms are exactly as good as the standing offer.

    None if every allowed price is better, or if no price can make up for the other terms.
    """
    weight = request.priorities.price
    if weight == 0:
        return None
    cap = request.budget_total / request.quantity
    without_price = buyer_score(terms.model_copy(update={"unit_price": round_half_up(cap) + 1}), request)
    points = 100 * (buyer_score(standing, request) - without_price)
    return round_half_up(cap - points * _cents_per_point(request)) if 0 < points < weight else None


def _cents_per_point(request: Request) -> float:
    cap = request.budget_total / request.quantity
    return FULL_PRICE_SCORE_DISCOUNT * cap / request.priorities.price
