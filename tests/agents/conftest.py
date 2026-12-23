import pytest

from negotiation_desk.agents.policy import Exchange, SupplierView
from negotiation_desk.domain.models import Terms


@pytest.fixture
def view(request_) -> SupplierView:
    standing = Terms(unit_price=98_000, delivery_days=18, warranty_months=12, payment_days=30)
    return SupplierView(
        brief=request_.public_brief(),
        round=2,
        rounds_left=4,
        standing=standing,
        standing_ok=True,
        competing=[standing.model_copy(update={"unit_price": 93_000})],
        target_price=80_000,
        history=[
            Exchange(
                round=0, ours="Please send us your offer.", theirs="We can offer 980 EUR.", terms=standing
            ),
            Exchange(round=1, ours="Is payment flexible?", theirs="Early payment helps us.", terms=standing),
        ],
        strategy="Offer immediate payment.",
    )
