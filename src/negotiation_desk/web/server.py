"""A thin HTTP layer over the desk. It serves this computer only."""

import socket
import threading
import webbrowser
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from typing import Annotated, Self

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from negotiation_desk import runs
from negotiation_desk.domain.models import Frozen
from negotiation_desk.graph.state import Json
from negotiation_desk.web.desk import NewRun, WebDesk
from negotiation_desk.web.eventlog import EventLog

HOST = "127.0.0.1"
STATIC = Path(str(resources.files("negotiation_desk.web"))) / "static"
_START_S = 1.0  # until the server listens
_HTTP_PORT = 80  # browsers leave it out of the address
_SAFE_METHODS = ("GET", "HEAD")
_RECORDED, _LIVE = (f'<meta name="desk-mode" content="{mode}">' for mode in ("recorded", "live"))
_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class Answer(Frozen):
    text: str = Field(min_length=1, max_length=2_000)


class Decision(Frozen):
    approved: bool
    reason: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _a_rejection_has_a_reason(self) -> Self:
        if not self.approved and not self.reason.strip():
            raise ValueError("say what should be better")
        return self


class LocalOnly:
    """Other sites can reach a local server through the visitor's browser. This keeps them out.

    A foreign name in Host means that somebody pointed their domain at this computer. A foreign Origin
    means that another site sent the request.
    """

    def __init__(self, app: ASGIApp, port: int) -> None:
        self._app = app
        names = (HOST, "localhost")
        self._hosts = {f"{name}:{port}" for name in names} | set(names if port == _HTTP_PORT else ())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host, origin = headers.get("host", ""), headers.get("origin")
        foreign = scope["method"] not in _SAFE_METHODS and origin not in (None, f"http://{host}")
        if host not in self._hosts or foreign:
            refusal = JSONResponse({"detail": "This desk only serves its own page."}, status_code=403)
            await refusal(scope, receive, send)
            return

        async def protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                added = MutableHeaders(scope=message)
                added["Content-Security-Policy"] = _POLICY
                added["X-Content-Type-Options"] = "nosniff"
                added["Referrer-Policy"] = "no-referrer"
                added["Cache-Control"] = "no-store"
            await send(message)

        await self._app(scope, receive, protected)


def create_app(desk: WebDesk, port: int) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await desk.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LocalOnly, port=port)

    async def known_log(run_id: str) -> EventLog:
        await desk.refresh(run_id)
        return desk.log(run_id)

    @app.exception_handler(runs.Refused)
    async def refused(_: Request, error: runs.Refused) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(runs.UnknownRun)
    async def unknown(_: Request, error: runs.UnknownRun) -> JSONResponse:
        return JSONResponse({"detail": "There is no such negotiation here."}, status_code=404)

    @app.get("/api/info")
    async def info() -> Json:
        return {"model": desk.model}

    @app.get("/api/runs")
    async def history() -> list[Json]:
        return desk.history()

    @app.post("/api/runs", status_code=201)
    async def start(new: NewRun) -> Json:
        return {"run_id": await desk.start(new)}

    @app.get("/api/runs/{run_id}/events", response_class=EventSourceResponse)
    async def events(
        log: Annotated[EventLog, Depends(known_log)], last_event_id: Annotated[int, Header(ge=0)] = 0
    ) -> AsyncIterator[ServerSentEvent]:
        if last_event_id >= len(log.events) and log.events[-1]["type"] == "finished":
            return
        async for event in log.follow(after=last_event_id):
            yield ServerSentEvent(data=event, id=str(event["seq"]))
            if event["type"] == "finished":
                return

    @app.post("/api/runs/{run_id}/answer", status_code=202)
    async def answer(run_id: str, answer: Answer) -> None:
        await desk.answer(run_id, answer.text)

    @app.post("/api/runs/{run_id}/decision", status_code=202)
    async def decide(run_id: str, decision: Decision) -> None:
        await desk.decide(run_id, decision.approved, decision.reason)

    @app.post("/api/runs/{run_id}/continue", status_code=202)
    async def resume(run_id: str) -> None:
        await desk.resume(run_id)

    @app.get("/")
    async def page() -> HTMLResponse:
        html = (STATIC / "index.html").read_text("utf-8")
        if _RECORDED not in html:
            raise HTTPException(500, "the page has no mode")
        return HTMLResponse(html.replace(_RECORDED, _LIVE))

    app.mount("/", StaticFiles(directory=STATIC))
    return app


class Server(uvicorn.Server):
    """Closes the desk first. An open page would otherwise be cut off in the middle of its stream."""

    def __init__(self, desk: WebDesk, config: uvicorn.Config) -> None:
        super().__init__(config)
        self._desk = desk

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        await self._desk.close()
        await super().shutdown(sockets)


def serve(model: str, port: int, open_browser: bool) -> None:
    url = f"http://{HOST}:{port}"
    try:
        listener = socket.create_server((HOST, port))
    except OSError as error:
        raise runs.Refused(f"Port {port} cannot be used ({error.strerror}). Try another: --port") from error
    print(f"Negotiation Desk is open at {url}. Stop it with Ctrl+C.")
    if open_browser:
        threading.Timer(_START_S, webbrowser.open, [url]).start()
    desk = WebDesk(model)
    config = uvicorn.Config(create_app(desk, port), log_level="warning", timeout_graceful_shutdown=1)
    Server(desk, config).run(sockets=[listener])
