import asyncio

import pytest

from negotiation_desk.domain.models import NegotiatorAction, OutboundMessage, SupplierReply, Terms
from negotiation_desk.suppliers.gateway import ResilientGateway, SupplierUnavailable

REPLY = SupplierReply(
    status="answer",
    terms=Terms(unit_price=1, delivery_days=1, warranty_months=12, payment_days=0),
    text="ok",
)
MESSAGE = OutboundMessage(
    message_id="r:s:1",
    run_id="r",
    supplier_id="s",
    round=1,
    action=NegotiatorAction(kind="ask", message="Hi"),
)


class Flaky:
    def __init__(self, failures: int, hang: bool = False) -> None:
        self.failures, self.hang, self.seen = failures, hang, []

    def supplier_ids(self):
        return ["s"]

    async def send(self, message):
        self.seen.append(message.message_id)
        if len(self.seen) <= self.failures:
            if self.hang:
                await asyncio.sleep(30)
            raise ConnectionError("down")
        return REPLY


async def test_gateway_retries_twice_then_raises_unavailable():
    inner = Flaky(failures=99)
    with pytest.raises(SupplierUnavailable, match="s"):
        await ResilientGateway(inner, backoff_s=0).send(MESSAGE)
    assert len(inner.seen) == 3


async def test_gateway_recovers_on_the_last_try():
    assert await ResilientGateway(Flaky(failures=2), backoff_s=0).send(MESSAGE) == REPLY


async def test_retry_after_timeout_reuses_the_message_id():
    inner = Flaky(failures=1, hang=True)
    assert await ResilientGateway(inner, timeout_s=0.02, backoff_s=0).send(MESSAGE) == REPLY
    assert inner.seen == ["r:s:1", "r:s:1"]


async def test_a_refused_message_is_not_retried():
    class Refuses(Flaky):
        async def send(self, message):
            self.seen.append(message.message_id)
            raise ValueError("no quote")

    inner = Refuses(failures=0)
    with pytest.raises(ValueError, match="no quote"):
        await ResilientGateway(inner, backoff_s=0).send(MESSAGE)
    assert len(inner.seen) == 1
