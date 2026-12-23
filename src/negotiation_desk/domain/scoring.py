"""How good a deal is for the buyer, and what price to aim for."""

from negotiation_desk.domain.models import Request, Terms

ROUNDS = 6
FULL_PRICE_SCORE_DISCOUNT = 0.4
OPENING_TARGET = 0.75
CLOSING_TARGET = 0.97
OPENING_DISCOUNT_ON_BEST = 0.9
EURO = 100


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def is_feasible(terms: Terms, request: Request) -> bool:
    return (
        terms.unit_price * request.quantity <= request.budget_total
        and terms.delivery_days <= request.latest_delivery_days
    )


def buyer_score(terms: Terms, request: Request) -> float:
    cap = request.budget_total / request.quantity
    weights = request.priorities
    weighted = (
        weights.price * _clamp((cap - terms.unit_price) / (FULL_PRICE_SCORE_DISCOUNT * cap))
        + weights.delivery * _clamp(1 - terms.delivery_days / request.latest_delivery_days)
        + weights.warranty * (terms.warranty_months - 12) / 24
        + weights.payment * terms.payment_days / 60
    )
    return weighted / 100


def target_price(request: Request, round: int, best_price: int | None) -> int:  # noqa: A002
    """Unit price to aim for this round. It rises towards the best known price, never to the cap."""
    ceiling = round_half_up(CLOSING_TARGET * request.unit_cap)
    high = min(ceiling, best_price) if best_price is not None else ceiling
    low = min(
        round_half_up(OPENING_TARGET * request.unit_cap), round_half_up(OPENING_DISCOUNT_ON_BEST * high)
    )
    progress = min(max(round, 1), ROUNDS) - 1
    target = low + (high - low) * progress // (ROUNDS - 1)
    return target - target % EURO if target >= EURO else target


def round_half_up(value: float) -> int:
    return int(value + 0.5)
