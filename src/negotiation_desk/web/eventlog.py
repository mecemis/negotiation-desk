"""The events of one run, in a file. A recording is such a file."""

import asyncio
import json
import time
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from negotiation_desk.graph.state import Json


class EventLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._events = _read(path)
        self._news = asyncio.Event()
        self._ended = False
        self._offset = (self._events[-1]["at"] if self._events else 0) - _now()

    @property
    def events(self) -> Sequence[Json]:
        return self._events

    def append(self, events: list[Json]) -> None:
        """Numbered from 1, so that a browser can say what it has already seen."""
        numbered = [
            {"seq": number, "at": _now() + self._offset, **event}
            for number, event in enumerate(events, start=len(self._events) + 1)
        ]
        if not numbered:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as file:
            file.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in numbered)
        self._events = [*self._events, *numbered]
        self._news.set()
        self._news = asyncio.Event()

    def end(self) -> None:
        """Lets everybody who follows go."""
        self._ended = True
        self._news.set()

    async def follow(self, after: int = 0) -> AsyncIterator[Json]:
        """Everything after this number, then whatever happens next, until the desk closes."""
        while True:
            news = self._news
            for event in self._events[after:]:
                after = event["seq"]
                yield event
            if self._ended:
                return
            if after >= len(self._events):
                await news.wait()


def _now() -> int:
    return round(time.monotonic() * 1000)


def _read(path: Path) -> list[Json]:
    """A crash can tear the last line. It is cut off, so that the next event starts on a line of its own."""
    if not path.exists():
        return []
    raw = path.read_bytes()
    whole = raw[: raw.rfind(b"\n") + 1]
    if whole != raw:
        path.write_bytes(whole)
    # Not splitlines(): a text may contain other characters that count as the end of a line.
    return [json.loads(line) for line in whole.split(b"\n") if line]
