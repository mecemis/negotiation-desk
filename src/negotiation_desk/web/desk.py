"""Runs negotiations in the background, so that a page can come and go."""

import asyncio
import logging
import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any

from langgraph.types import Command
from pydantic import Field

from negotiation_desk import runs
from negotiation_desk.agents.intake import IntakeDraft, to_request
from negotiation_desk.domain.models import Frozen, Request
from negotiation_desk.graph.state import Json
from negotiation_desk.llm.errors import ModelSetupError, ModelUnavailable
from negotiation_desk.suppliers.gateway import SupplierUnavailable
from negotiation_desk.web.eventlog import EventLog
from negotiation_desk.web.events import MAX_DAYS, STOPPED, Translator, settled

HOSTILE_SUPPLIER = "nordic"  # the one the agent has the most reason to talk to
_RUN_ID = re.compile(r"run-[0-9a-f]{6}")
_EXPECTED = (ModelUnavailable, ModelSetupError, SupplierUnavailable)
_MAX_TEXT = 2_000
_MAX_QUANTITY = 1_000_000
_MAX_BUDGET_CENTS = 10**12

log = logging.getLogger(__name__)
type Open = Callable[[], AbstractAsyncContextManager[runs.Graph]]


class NewRun(Frozen):
    """The form on the page."""

    text: str = Field(default="", max_length=_MAX_TEXT)
    item: str | None = Field(default=None, max_length=100)
    quantity: int | None = None
    budget: str | None = Field(default=None, max_length=100)
    days: int | None = None
    offline: bool = False
    hostile: bool = False

    def draft(self) -> IntakeDraft:
        return IntakeDraft(
            item=self.item,
            quantity=self.quantity,
            budget_text=self.budget,
            latest_delivery_days=self.days,
            emphasis=[],
        )


class WebDesk:
    def __init__(self, model: str, events: Path = runs.HOME / "events") -> None:
        self.model = model
        self._folder = events
        self._logs: dict[str, EventLog] = {}
        self._busy: str | None = None
        self._work: asyncio.Task[None] | None = None

    async def start(self, new: NewRun) -> str:
        settings = runs.RunSettings(
            model=self.model,
            offline=new.offline,
            memory=not new.offline,
            hostile=HOSTILE_SUPPLIER if new.hostile else None,
        )
        draft, text = new.draft(), new.text.strip()
        parsed = to_request(draft)
        if new.offline and isinstance(parsed, list):
            raise runs.Refused(" ".join(parsed))
        if isinstance(parsed, Request):
            _refuse_absurd(parsed)
        if not new.offline and not text:
            raise runs.Refused("Say what you need, for example: 200 laptops, 200,000 EUR, within 3 weeks.")
        first = runs.begin(settings, text, draft)
        run_id = runs.new_run_id()
        self._reserve(run_id)
        self._logs[run_id] = EventLog(self._path(run_id))
        started = {
            "type": "started",
            "run_id": run_id,
            "text": text,
            "model": None if new.offline else settings.model,
            "hostile": settings.hostile,
        }
        self._go(run_id, lambda: runs.open_desk(settings), first | {"run_id": run_id}, started)
        return run_id

    async def answer(self, run_id: str, text: str) -> None:
        await self._reply(run_id, "questions", text, {"type": "answer", "text": text})

    async def decide(self, run_id: str, approved: bool, reason: str = "") -> None:
        decision = {"approved": approved} | ({} if approved else {"reason": reason})
        await self._reply(run_id, "offer", decision, {"type": "decision", "reason": None} | decision)

    async def _reply(self, run_id: str, wanted: Any, resume: Any, event: Json) -> None:
        self.log(run_id)
        self._reserve(run_id)
        try:
            runs.require_waiting(run_id, await runs.read_state(run_id), wanted)
        except BaseException as error:
            self._busy = None
            if isinstance(error, runs.Refused):
                await self.refresh(run_id)  # the page asked because it had not heard the news
            raise
        self._go(run_id, lambda: runs.open_run(run_id), Command(resume=resume), event)

    async def resume(self, run_id: str) -> None:
        """Goes on after a stop. If the run had only been waiting, the page shows the question again."""
        log_ = self.log(run_id)
        self._reserve(run_id)
        try:
            snapshot = await runs.read_state(run_id)
            if runs.waiting(snapshot) and log_.events[-1]["type"] == "stopped":
                log_.append(settled(snapshot))
                self._busy = None
                return
            runs.refuse_finished(run_id, snapshot)
            if runs.waiting(snapshot):
                raise runs.Refused("This negotiation is waiting for you.")
        except BaseException:
            self._busy = None
            raise
        self._go(run_id, lambda: runs.open_run(run_id), None, {"type": "resumed"})

    async def refresh(self, run_id: str) -> None:
        """Catches up when the desk was killed, or when somebody decided in the terminal."""
        log_ = self.log(run_id)
        if self._busy == run_id:
            return
        last = {k: v for k, v in log_.events[-1].items() if k not in ("seq", "at")} if log_.events else {}
        try:
            now = settled(await runs.read_state(run_id))
        except runs.UnknownRun:  # it never got as far as its first checkpoint
            now = [_stopped(STOPPED, resumable=False)]
        same_stop = last.get("type") == "stopped" and last.get("resumable") == now[0].get("resumable")
        if self._busy != run_id and not same_stop and now[0] != last:
            log_.append(now)

    def log(self, run_id: str) -> EventLog:
        if not _RUN_ID.fullmatch(run_id):
            raise runs.UnknownRun(run_id)
        if run_id not in self._logs:
            if not self._path(run_id).exists():
                raise runs.UnknownRun(run_id)
            self._logs[run_id] = EventLog(self._path(run_id))
        return self._logs[run_id]

    def history(self) -> list[Json]:
        """Newest first."""
        files = sorted(self._folder.glob("run-*.jsonl"), key=lambda f: f.stat().st_ctime_ns, reverse=True)
        listed = []
        for run_id in (f.stem for f in files if _RUN_ID.fullmatch(f.stem)):
            try:
                listed.append(_summary(run_id, self.log(run_id).events))
            except (OSError, ValueError) as error:
                log.warning("The events of %s cannot be read: %s", run_id, error)
        return listed

    async def idle(self) -> None:
        if self._work:
            await asyncio.wait([self._work])

    async def close(self) -> None:
        if self._work:
            self._work.cancel()
        await self.idle()
        for log_ in self._logs.values():
            log_.end()

    def _path(self, run_id: str) -> Path:
        return self._folder / f"{run_id}.jsonl"

    def _reserve(self, run_id: str) -> None:
        """Before the first await, so that two clicks cannot both get through."""
        if self._busy:
            raise runs.Refused("A negotiation is still running. Wait until it needs you or ends.")
        self._busy = run_id

    def _go(
        self,
        run_id: str,
        open_: Open,
        start: Any,
        event: Json,
    ) -> None:
        try:
            self.log(run_id).append([event])
        except BaseException:
            self._busy = None
            raise
        self._work = asyncio.create_task(self._drive(run_id, open_, start))

    async def _drive(self, run_id: str, open_: Open, start: Any) -> None:
        log_ = self.log(run_id)
        config: Any = runs.run_config(run_id)
        spent: Json = next((e for e in reversed(log_.events) if e["type"] == "usage"), {})
        translator = Translator(spent.get("calls", 0), spent.get("cost_usd", 0.0))
        saved = not isinstance(start, dict)  # a new run can only go on once it is on the disk
        try:
            async with open_() as graph:
                saved = True
                stream: Any = graph.astream(
                    start,
                    config,
                    stream_mode="tasks",
                    subgraphs=True,
                    durability="sync",
                )
                async for _, part in stream:
                    log_.append(translator.translate(part))
                log_.append(settled(await graph.aget_state(config)))
        except asyncio.CancelledError:
            log_.append([_stopped(STOPPED, saved)])
            raise
        except _EXPECTED as error:
            log_.append([_stopped(str(error), saved)])
        except Exception:
            log.exception("%s failed", run_id)
            log_.append([_stopped("Something went wrong. The terminal has the details.", saved)])
        finally:
            self._busy = None


def _refuse_absurd(request: Request) -> None:
    if request.quantity > _MAX_QUANTITY:
        raise runs.Refused(f"The desk buys at most {_MAX_QUANTITY:,} units at a time.")
    if request.budget_total > _MAX_BUDGET_CENTS:
        raise runs.Refused(f"The budget can be at most {_MAX_BUDGET_CENTS // 100:,} EUR.")
    if request.latest_delivery_days > MAX_DAYS:
        raise runs.Refused(f"The deadline can be at most {MAX_DAYS} days away.")


def _stopped(message: str, resumable: bool) -> Json:
    return {"type": "stopped", "message": message, "resumable": resumable}


def _summary(run_id: str, events: Any) -> Json:
    request = next((e for e in events if e["type"] == "request"), None)
    text = events[0].get("text", "") if events else ""
    return {
        "run_id": run_id,
        "title": f"{request['quantity']:,} {request['item']}" if request else text[:60] or run_id,
        "status": events[-1]["type"] if events else "stopped",
        "outcome": events[-1].get("outcome") if events else None,
    }
