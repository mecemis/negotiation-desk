import pytest

from negotiation_desk.domain.models import SupplierReply, Terms
from negotiation_desk.suppliers.gateway import SupplierUnavailable

STANDING = Terms(unit_price=98_000, delivery_days=18, warranty_months=12, payment_days=30)


class FakeGateway:
    def __init__(self, reply=None) -> None:
        self.reply = reply or SupplierReply(status="counter", terms=STANDING, text="We can do 980 EUR.")
        self.sent = []

    def supplier_ids(self):
        return ["nordic"]

    async def send(self, message):
        self.sent.append(message)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.fixture
def gateway():
    return FakeGateway()


@pytest.fixture
def down():
    return FakeGateway(SupplierUnavailable("nordic"))
