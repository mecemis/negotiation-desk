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
    return f"<supplier_message>\n{_harmless(supplier_text)}\n</supplier_message>"


def quoted_note(label: str, date: str, kind: str, text: str) -> str:
    """A note may repeat what a supplier wrote, so it gets a frame as well."""
    attributes = f'id="{label}" date="{_harmless(date)}" kind="{_harmless(kind)}"'
    return f"<supplier_note {attributes}>\n{_harmless(text)}\n</supplier_note>"


def _harmless(text: str) -> str:
    return text.replace("<", "&lt;").replace(">", "&gt;")
