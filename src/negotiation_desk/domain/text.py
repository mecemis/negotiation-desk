"""Terms and money as text."""

from negotiation_desk.domain.models import Terms


def euros(cents: int) -> str:
    return f"{cents / 100:,.2f}".removesuffix(".00") + " EUR"


def describe(terms: Terms) -> str:
    return (
        f"{euros(terms.unit_price)} per unit, delivery in {terms.delivery_days} days, "
        f"{terms.warranty_months} months warranty, payment in {terms.payment_days} days"
    )
