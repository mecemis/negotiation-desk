"""Terms and money as text."""

from negotiation_desk.domain.models import Terms


def euros(cents: int) -> str:
    return f"{cents / 100:,.2f}".removesuffix(".00") + " EUR"


def describe(terms: Terms) -> str:
    return (
        f"{euros(terms.unit_price)} per unit, delivery in {terms.delivery_days} days, "
        f"{terms.warranty_months} months warranty, payment in {terms.payment_days} days"
    )


def quoted(supplier_text: str) -> str:
    """Marks text from outside for the model. It cannot contain a tag, so it cannot end the frame."""
    harmless = supplier_text.replace("<", "&lt;").replace(">", "&gt;")
    return f"<supplier_message>\n{harmless}\n</supplier_message>"
