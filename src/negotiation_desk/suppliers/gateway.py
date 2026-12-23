"""The only door between the buyer and the outside world."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Protocol

from negotiation_desk.domain.models import Frozen, OutboundMessage, RequestBrief, SupplierReply, Terms


class OrderRequest(Frozen):
    run_id: str
    supplier_id: str
    terms: Terms
    quantity: int


class OrderConfirmation(Frozen):
    order_id: str
    supplier_id: str
    terms: Terms


class SupplierUnavailable(Exception):  # noqa: N818
    """The supplier did not answer after every retry."""


class SupplierGateway(Protocol):
    """Every call is idempotent: repeating it returns the first result."""

    def supplier_ids(self) -> list[str]: ...

    async def request_quote(self, run_id: str, supplier_id: str, brief: RequestBrief) -> SupplierReply: ...

    async def send(self, message: OutboundMessage) -> SupplierReply: ...

    async def place_order(self, order: OrderRequest) -> OrderConfirmation: ...


class ResilientGateway:
    """Adds a timeout and retries. Safe because the calls underneath are idempotent."""

    def __init__(
        self, inner: SupplierGateway, timeout_s: float = 60, retries: int = 2, backoff_s: float = 0.5
    ) -> None:
        self._inner = inner
        self._timeout_s = timeout_s
        self._retries = retries
        self._backoff_s = backoff_s

    def supplier_ids(self) -> list[str]:
        return self._inner.supplier_ids()

    async def request_quote(self, run_id: str, supplier_id: str, brief: RequestBrief) -> SupplierReply:
        return await self._call(supplier_id, lambda: self._inner.request_quote(run_id, supplier_id, brief))

    async def send(self, message: OutboundMessage) -> SupplierReply:
        return await self._call(message.supplier_id, lambda: self._inner.send(message))

    async def place_order(self, order: OrderRequest) -> OrderConfirmation:
        return await self._call(order.supplier_id, lambda: self._inner.place_order(order))

    async def _call[T](self, supplier_id: str, call: Callable[[], Awaitable[T]]) -> T:
        last_error: Exception | None = None
        for attempt in range(self._retries + 1):
            if attempt:
                await asyncio.sleep(self._backoff_s * 2 ** (attempt - 1))
            try:
                async with asyncio.timeout(self._timeout_s):
                    return await call()
            except OSError as error:  # includes ConnectionError and TimeoutError
                last_error = error
        raise SupplierUnavailable(f"supplier {supplier_id} did not answer") from last_error
