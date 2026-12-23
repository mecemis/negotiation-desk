"""Fictional suppliers behind the gateway. Their secrets live in this file's own database."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from negotiation_desk.domain.models import OutboundMessage, RequestBrief, SupplierReply, Terms
from negotiation_desk.suppliers.economics import SupplierProfile, SupplierState, decide, opening_terms
from negotiation_desk.suppliers.gateway import OrderConfirmation, OrderRequest
from negotiation_desk.suppliers.wording import Wording, opening_text

_SCHEMA = """
CREATE TABLE IF NOT EXISTS replies (message_id TEXT PRIMARY KEY, reply TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS states (
    run_id TEXT NOT NULL, supplier_id TEXT NOT NULL, state TEXT NOT NULL, PRIMARY KEY (run_id, supplier_id)
);
CREATE TABLE IF NOT EXISTS orders (run_id TEXT PRIMARY KEY, confirmation TEXT NOT NULL);
"""
_BUSY_TIMEOUT_S = 30


class SupplierSimulator:
    def __init__(self, db_path: Path, profiles: list[SupplierProfile], wording: Wording) -> None:
        self._db_path = db_path
        self._profiles = {p.id: p for p in profiles}
        self._wording = wording
        self._locks: defaultdict[tuple[str, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    def supplier_ids(self) -> list[str]:
        return list(self._profiles)

    async def request_quote(self, run_id: str, supplier_id: str, brief: RequestBrief) -> SupplierReply:
        profile = self._profile(supplier_id)
        message_id = f"{run_id}:{supplier_id}:0"
        async with self._locks[run_id, supplier_id], self._db() as db:
            if stored := await self._stored_reply(db, message_id):
                return stored
            state = SupplierState(standing=opening_terms(profile))
            text = opening_text(profile, state.standing)
            reply = SupplierReply(status="counter", terms=state.standing, text=text)
            await self._store(db, message_id, run_id, supplier_id, reply, state)
            return reply

    async def send(self, message: OutboundMessage) -> SupplierReply:
        profile = self._profile(message.supplier_id)
        async with self._locks[message.run_id, message.supplier_id], self._db() as db:
            if stored := await self._stored_reply(db, message.message_id):
                return stored
            state = await self._state(db, message.run_id, message.supplier_id)
            asks = message.action.kind == "ask"
            topic = await self._wording.classify(message.action.message) if asks else None
            decision = decide(profile, state, message.action, topic)
            text = await self._wording.phrase(profile, decision)
            reply = SupplierReply(status=decision.status, terms=decision.terms, text=text)
            await self._store(
                db, message.message_id, message.run_id, message.supplier_id, reply, decision.state
            )
            return reply

    async def place_order(self, order: OrderRequest) -> OrderConfirmation:
        async with self._locks[order.run_id, "order"], self._db() as db:
            row = await self._one(db, "SELECT confirmation FROM orders WHERE run_id = ?", order.run_id)
            if row:
                return OrderConfirmation.model_validate_json(row)
            if order.terms not in await self._offered_terms(db, order.run_id, order.supplier_id):
                raise ValueError(f"terms never agreed with {order.supplier_id}")
            confirmation = OrderConfirmation(
                order_id=f"PO-{order.run_id}", supplier_id=order.supplier_id, terms=order.terms
            )
            await db.execute(
                "INSERT INTO orders VALUES (?, ?)", (order.run_id, confirmation.model_dump_json())
            )
            await db.commit()
            return confirmation

    def _profile(self, supplier_id: str) -> SupplierProfile:
        if supplier_id not in self._profiles:
            raise ValueError(f"unknown supplier {supplier_id}")
        return self._profiles[supplier_id]

    @asynccontextmanager
    async def _db(self) -> AsyncIterator[aiosqlite.Connection]:
        async with aiosqlite.connect(self._db_path, timeout=_BUSY_TIMEOUT_S) as db:
            await db.executescript(_SCHEMA)
            yield db

    @staticmethod
    async def _one(db: aiosqlite.Connection, query: str, *args: str) -> str | None:
        async with db.execute(query, args) as cursor:
            row = await cursor.fetchone()
        return str(row[0]) if row else None

    async def _stored_reply(self, db: aiosqlite.Connection, message_id: str) -> SupplierReply | None:
        row = await self._one(db, "SELECT reply FROM replies WHERE message_id = ?", message_id)
        return SupplierReply.model_validate_json(row) if row else None

    @staticmethod
    async def _offered_terms(db: aiosqlite.Connection, run_id: str, supplier_id: str) -> list[Terms]:
        """Offers do not expire during a run, so any of them can be ordered."""
        prefix = f"{run_id}:{supplier_id}:"
        query = "SELECT reply FROM replies WHERE substr(message_id, 1, length(?)) = ?"
        async with db.execute(query, (prefix, prefix)) as cursor:
            return [SupplierReply.model_validate_json(row[0]).terms async for row in cursor]

    async def _state(self, db: aiosqlite.Connection, run_id: str, supplier_id: str) -> SupplierState:
        row = await self._one(
            db, "SELECT state FROM states WHERE run_id = ? AND supplier_id = ?", run_id, supplier_id
        )
        if row is None:
            raise ValueError(f"no quote from {supplier_id} in run {run_id}")
        return SupplierState.model_validate_json(row)

    @staticmethod
    async def _store(
        db: aiosqlite.Connection,
        message_id: str,
        run_id: str,
        supplier_id: str,
        reply: SupplierReply,
        state: SupplierState,
    ) -> None:
        """Reply and state change together or not at all."""
        await db.execute("INSERT INTO replies VALUES (?, ?)", (message_id, reply.model_dump_json()))
        await db.execute(
            "INSERT OR REPLACE INTO states VALUES (?, ?, ?)", (run_id, supplier_id, state.model_dump_json())
        )
        await db.commit()
