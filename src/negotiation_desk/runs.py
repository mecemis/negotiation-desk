"""Opens a desk: storage, suppliers, models and the graph, wired together."""

import json
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot

from negotiation_desk.agents.intake import IntakeDraft, to_request
from negotiation_desk.agents.llm_agent import LlmNegotiator, LlmStrategist
from negotiation_desk.agents.policy import NoStrategy
from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.attacks import load_attacks
from negotiation_desk.graph.main import build_graph
from negotiation_desk.graph.state import Deps, Json
from negotiation_desk.knowledge.notes import demo_documents
from negotiation_desk.knowledge.store import Memory, open_memory
from negotiation_desk.llm.client import LangChainLlm, Llm
from negotiation_desk.llm.factory import DEFAULT_MODEL, create_model, max_parallel, normalise
from negotiation_desk.suppliers.economics import SupplierProfile
from negotiation_desk.suppliers.gateway import ResilientGateway
from negotiation_desk.suppliers.hostile import HostileWording
from negotiation_desk.suppliers.llm_wording import LlmWording
from negotiation_desk.suppliers.simulator import SupplierSimulator
from negotiation_desk.suppliers.wording import TemplateWording, Wording

HOME = Path(".desk")
Graph = CompiledStateGraph[Any, Any, Any, Any]


class RunSettings(Frozen):
    """Stored with the run, so that later commands continue it the same way."""

    model: str = DEFAULT_MODEL
    fallback_model: str | None = None
    live_wording: bool = False
    offline: bool = False
    strategist: bool = False
    memory: bool = False
    hostile: str | None = None  # a supplier whose messages try to steer the agent


class UnknownRun(Exception):  # noqa: N818
    """There is no run with this id here."""


class Refused(Exception):  # noqa: N818
    """The command makes no sense right now. The message says why."""


def new_run_id() -> str:
    return f"run-{secrets.token_hex(3)}"


def run_config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


def check_models(settings: RunSettings) -> None:
    """Fails early on a model name nobody could use."""
    for spec in (settings.model, settings.fallback_model):
        if spec and not settings.offline:
            normalise(spec)


def begin(settings: RunSettings, text: str | None, draft: IntakeDraft) -> Json:
    """What a new run starts with. A complete draft makes reading the text unnecessary."""
    check_models(settings)
    first: Json = {"settings": settings.model_dump(mode="json"), "request_text": text or ""}
    parsed = to_request(draft)
    if not isinstance(parsed, list):
        return first | {"request": parsed.model_dump(mode="json")}
    if settings.offline:
        raise Refused(f"Offline mode needs --item, --quantity, --budget and --days. {' '.join(parsed)}")
    if not text:
        raise Refused('Say what you need: desk run "200 laptops, 200,000 EUR, within 3 weeks"')
    return first


def waiting(snapshot: StateSnapshot) -> Json | None:
    """What the run wants to know from a person, or None."""
    return next((i.value for task in snapshot.tasks for i in task.interrupts), None)


def refuse_finished(run_id: str, snapshot: StateSnapshot) -> None:
    if outcome := snapshot.values.get("outcome"):
        raise Refused(f"{run_id} is already finished: {outcome.replace('_', ' ')}.")


def require_waiting(run_id: str, snapshot: StateSnapshot, wanted: Literal["questions", "offer"]) -> None:
    refuse_finished(run_id, snapshot)
    names = {"questions": "an answer", "offer": "your approval"}
    asked = waiting(snapshot)
    if asked is None:
        raise Refused(f"{run_id} was stopped on the way. Continue with: desk resume {run_id}")
    if wanted not in asked:
        actual = names["questions" if "questions" in asked else "offer"]
        raise Refused(f"{run_id} is not waiting for {names[wanted]}. It is waiting for {actual}.")


def create_llm(settings: RunSettings) -> Llm:
    fallback = create_model(settings.fallback_model) if settings.fallback_model else None
    return LangChainLlm(create_model(settings.model), fallback, max_parallel(settings.model))


def default_profiles() -> list[SupplierProfile]:
    raw = resources.files("negotiation_desk.suppliers").joinpath("data", "default.json").read_text("utf-8")
    return [SupplierProfile.model_validate(p) for p in json.loads(raw)]


@asynccontextmanager
async def open_desk(settings: RunSettings) -> AsyncIterator[Graph]:
    HOME.mkdir(exist_ok=True)
    llm = None if settings.offline else create_llm(settings)
    async with _storage() as saver, _memory(settings) as memory:
        yield build_graph(_deps(settings, llm, memory), saver)


@asynccontextmanager
async def _memory(settings: RunSettings) -> AsyncIterator[Memory | None]:
    if not settings.memory:
        yield None
        return
    async with open_archive() as memory:
        yield memory


@asynccontextmanager
async def open_archive() -> AsyncIterator[Memory]:
    """The desk's memory. It starts with the documents of the demo suppliers."""
    HOME.mkdir(exist_ok=True)
    async with open_memory(HOME / "memory.sqlite") as memory:
        stored = {n.id for p in default_profiles() for n in await memory.notes(p.id)}
        if missing := [d.as_note() for d in demo_documents() if d.id not in stored]:
            await memory.add(missing)
        yield memory


@asynccontextmanager
async def open_run(run_id: str, model: str | None = None) -> AsyncIterator[Graph]:
    """Reopens an existing run with the settings it was started with, or a model chosen since then."""
    settings = await _stored_settings(run_id)
    chosen = HOME / "models" / f"{run_id}.txt"  # outside the graph: a stopped run must resume unchanged
    if model:
        changed = settings.model_copy(update={"model": model})
        check_models(changed)
        if not settings.offline:
            create_llm(changed)  # fails here, before the choice is kept, if the model cannot start
        chosen.parent.mkdir(exist_ok=True)
        chosen.write_text(model, "utf-8")
    if chosen.exists():
        settings = settings.model_copy(update={"model": chosen.read_text("utf-8")})
    async with open_desk(settings) as graph:
        yield graph


async def read_state(run_id: str) -> StateSnapshot:
    """Where a run stands. Needs no model, so it also works while none can be reached."""
    settings = await _stored_settings(run_id)
    async with open_desk(settings.model_copy(update={"offline": True, "memory": False})) as graph:
        return await graph.aget_state(run_config(run_id))  # type: ignore[arg-type]


async def _stored_settings(run_id: str) -> RunSettings:
    if not (HOME / "checkpoints.sqlite").exists():
        raise UnknownRun(run_id)
    async with _storage() as saver:
        stored = await saver.aget_tuple(run_config(run_id))  # type: ignore[arg-type]
    if stored is None:
        raise UnknownRun(run_id)
    return RunSettings.model_validate(stored.checkpoint["channel_values"]["settings"])


@asynccontextmanager
async def _storage() -> AsyncIterator[AsyncSqliteSaver]:
    async with AsyncSqliteSaver.from_conn_string(str(HOME / "checkpoints.sqlite")) as saver:
        yield saver


def _deps(settings: RunSettings, llm: Llm | None, memory: Memory | None) -> Deps:
    wording: Wording = TemplateWording()
    if llm and settings.live_wording:
        wording = LlmWording(llm, on_usage=lambda _: None)
    if settings.hostile:
        wording = HostileWording(wording, settings.hostile, [a.text for a in load_attacks("dev")])
    simulator = SupplierSimulator(HOME / "suppliers.sqlite", default_profiles(), wording)
    return Deps(
        gateway=ResilientGateway(simulator, timeout_s=400),
        negotiator=LlmNegotiator(llm) if llm else RuleBot(),
        strategist=LlmStrategist(llm) if llm and settings.strategist else NoStrategy(),
        screen_llm=llm,
        intake_llm=llm,
        memory=memory,
    )
