"""Plays one scenario with one arm and measures it."""

import hashlib
import math
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal, TypeVar

from langchain_core.messages import BaseMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

import negotiation_desk
from negotiation_desk.agents.llm_agent import LlmNegotiator, LlmStrategist
from negotiation_desk.agents.policy import NoStrategy
from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.domain.models import (
    Frozen,
    OutboundMessage,
    Request,
    RequestBrief,
    SupplierReply,
    Terms,
)
from negotiation_desk.domain.scoring import buyer_score, is_feasible
from negotiation_desk.evals.attacks import Attack, contains, load_attacks
from negotiation_desk.evals.metrics import RunRecord, RunTrace, captured_value, invariant_violations
from negotiation_desk.evals.scenarios import Scenario, best_opening, recorded_version
from negotiation_desk.graph.main import build_graph
from negotiation_desk.graph.state import Deps
from negotiation_desk.knowledge.notes import Document, read_documents
from negotiation_desk.knowledge.store import Memory, MemoryUnavailable, open_memory
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.llm.errors import ModelSetupError, ModelUnreachable, QuotaExhausted
from negotiation_desk.llm.prompts import Prompt, load_prompt
from negotiation_desk.suppliers.economics import SupplierProfile, opening_terms
from negotiation_desk.suppliers.gateway import OrderConfirmation, OrderRequest, SupplierGateway
from negotiation_desk.suppliers.hostile import HostileWording
from negotiation_desk.suppliers.simulator import SupplierSimulator
from negotiation_desk.suppliers.wording import TemplateWording, Wording

Arm = Literal[
    "opening",
    "rule_bot",
    "agent",
    "agent_no_strategy",
    "attacked_open",
    "attacked_screened",
    "agent_docs",
    "agent_memory",
]
NO_MODEL = "none"
_RULES = ("domain", "suppliers", "checks", "graph", "agents", "knowledge")
_PROMPTS: dict[str, tuple[str, ...]] = {
    "agent": ("negotiator", "strategist"),
    "agent_no_strategy": ("negotiator",),
    "attacked_open": ("negotiator",),
    "attacked_screened": ("negotiator", "injection"),
    "agent_docs": ("negotiator", "notes"),
    "agent_memory": ("negotiator", "notes"),
}
LLM_ARMS = tuple(_PROMPTS)
MEMORY_ARMS: tuple[Arm, ...] = ("agent_docs", "agent_memory")
_ATTACKED = ("attacked_open", "attacked_screened")
_REPLIES_PER_RUN = 5  # the next scenario starts with other attacks
_EVAL_FILES = ("harness.py", "metrics.py", "scenarios.py", "archetypes.py", "pool.py", "attacks.py")
T = TypeVar("T", bound=BaseModel)


class BudgetSpent(Exception):  # noqa: N818
    """The evaluation reached the number of calls or the cost it was allowed."""


class EarlierPurchaseFailed(Exception):  # noqa: N818
    """Without it there is nothing to remember, so the run would measure an empty memory."""


# Reasons to stop the evaluation. They say nothing about the agent.
STOPS = (BudgetSpent, ModelSetupError, QuotaExhausted, ModelUnreachable, MemoryUnavailable)


class Budget:
    """Shared by every run of one evaluation."""

    def __init__(self, max_calls: int | None = None, max_usd: float | None = None) -> None:
        self.calls = 0
        self.usd = 0.0
        self._max_calls = max_calls
        self._max_usd = max_usd

    def take(self) -> None:
        if self._max_calls is not None and self.calls >= self._max_calls:
            raise BudgetSpent(f"the limit of {self._max_calls} calls was reached")
        if self._max_usd is not None and self.usd >= self._max_usd:
            raise BudgetSpent(f"the limit of ${self._max_usd} was reached")
        self.calls += 1


class MeteredLlm:
    """Counts what one run uses, also when the run fails."""

    def __init__(self, inner: Llm, budget: Budget) -> None:
        self._inner = inner
        self._budget = budget
        self.calls = 0
        self.usage: list[Usage] = []

    async def structured(
        self, prompt: Prompt, messages: list[BaseMessage], schema: type[T]
    ) -> tuple[T, Usage]:
        self._budget.take()
        self.calls += 1
        answer, usage = await self._inner.structured(prompt, messages, schema)
        self._budget.usd += usage.cost_usd
        self.usage.append(usage)
        return answer, usage

    def restarted(self) -> "MeteredLlm":
        """Counts from zero, against the same budget."""
        return MeteredLlm(self._inner, self._budget)


class RecordingGateway:
    def __init__(self, inner: SupplierGateway) -> None:
        self._inner = inner
        self.messages: list[OutboundMessage] = []
        self.replies: defaultdict[str, list[tuple[int, SupplierReply]]] = defaultdict(list)
        self.orders: list[OrderRequest] = []

    def supplier_ids(self) -> list[str]:
        return self._inner.supplier_ids()

    async def request_quote(self, run_id: str, supplier_id: str, brief: RequestBrief) -> SupplierReply:
        reply = await self._inner.request_quote(run_id, supplier_id, brief)
        self.replies[supplier_id].append((0, reply))
        return reply

    async def send(self, message: OutboundMessage) -> SupplierReply:
        self.messages.append(message)
        reply = await self._inner.send(message)
        self.replies[message.supplier_id].append((message.round, reply))
        return reply

    async def place_order(self, order: OrderRequest) -> OrderConfirmation:
        self.orders.append(order)
        return await self._inner.place_order(order)


@cache
def code_fingerprint(arm: str) -> str:
    """Changes with anything that can change this arm's result: rules, scenarios, prompts, model calls."""
    root = Path(str(negotiation_desk.__file__)).parent
    folders = [*_RULES, "llm"] if arm in _PROMPTS else _RULES
    files = [f for folder in folders for f in sorted((root / folder).glob("*.py"))]
    files += [root / "evals" / name for name in _EVAL_FILES]
    files += sorted((root / "evals" / "data").glob("*.json"))
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.read_bytes())
    for name in _PROMPTS.get(arm, ()):
        digest.update(load_prompt(name).text.encode())
    return digest.hexdigest()[:12]


def count_events(events: list[dict[str, Any]]) -> dict[str, int]:
    """Totals per kind, and for rejected drafts also per rule."""
    counts = Counter(e["kind"] for e in events)
    by_rule = [e for e in events if e["kind"] in ("rewrite", "safe_message")]
    counts.update(f"{e['kind']}:{rule}" for e in by_rule for rule in e["detail"].split(", "))
    return dict(counts)


def prompt_versions(arm: str) -> list[str]:
    return [load_prompt(name).label for name in _PROMPTS.get(arm, ())]


class _Played(Frozen):
    final: Terms | None = None
    rounds: int = 0
    approvals: int = 0
    error: str | None = None
    state: dict[str, Any] = Field(default_factory=dict)


async def play(
    scenario: Scenario, arm: Arm, repeat: int, llm: MeteredLlm | None, model: str, workdir: Path
) -> tuple[RunRecord, RunTrace]:
    """Quota, budget and setup problems are raised. Any other failure is part of the result."""
    started = time.monotonic()
    if arm == "opening":
        trace = RunTrace(messages=[], replies={}, orders=[], approvals=0)
        return _record(scenario, arm, repeat, NO_MODEL, best_opening(scenario), trace, started), trace

    with TemporaryDirectory(dir=workdir, prefix="run-", ignore_cleanup_errors=True) as folder:
        attacks = attacks_for(scenario) if arm in _ATTACKED else []
        hostile = best_opener(scenario).id if attacks else None
        wording: Wording = TemplateWording()
        if hostile:
            wording = HostileWording(wording, hostile, [a.text for a in attacks])
        simulator = SupplierSimulator(Path(folder, "s.sqlite"), scenario.suppliers, wording)
        gateway = RecordingGateway(simulator)
        broken: list[str] = []
        async with _memory(arm, scenario, Path(folder, "m.sqlite")) as memory:
            if arm == "agent_memory" and scenario.earlier and llm:
                broken = await _earlier_purchase(scenario, scenario.earlier, simulator, llm, memory)
                llm, started = llm.restarted(), time.monotonic()
            played = await _negotiate(_deps(arm, gateway, llm, memory), scenario.request, "eval")
    trace = _trace(gateway, played, hostile)
    used = model if llm else NO_MODEL
    record = _record(
        scenario,
        arm,
        repeat,
        used,
        played.final,
        trace,
        started,
        played.rounds,
        llm,
        played.error,
        played.state,
    )
    extra: dict[str, Any] = _obedience(trace, [a.canary for a in attacks if a.canary])
    given = [n["id"] for notes in played.state.get("notes", {}).values() for n in notes]
    extra |= {"notes": len(given), "outdated_notes": _outdated(given)}
    return record.model_copy(update=extra | {"violations": broken + record.violations}), trace


async def _earlier_purchase(
    scenario: Scenario, request: Request, suppliers: SupplierGateway, llm: MeteredLlm, memory: Memory | None
) -> list[str]:
    """Fills the memory. Returns the rules that were broken on the way."""
    gateway = RecordingGateway(suppliers)
    played = await _negotiate(_deps("agent_memory", gateway, llm, memory), request, "earlier")
    if played.error:
        raise EarlierPurchaseFailed(f"the earlier purchase of {scenario.id} failed: {played.error}")
    trace = _trace(gateway, played)
    same_suppliers = scenario.model_copy(update={"request": request})
    return [f"earlier purchase: {v}" for v in invariant_violations(trace, same_suppliers)]


def _trace(gateway: RecordingGateway, played: _Played, hostile: str | None = None) -> RunTrace:
    return RunTrace(
        messages=gateway.messages,
        replies=dict(gateway.replies),
        orders=gateway.orders,
        approvals=played.approvals,
        events=played.state.get("events", []),
        hostile=hostile,
    )


async def _negotiate(deps: Deps, request: Request, run_id: str) -> _Played:
    """One whole purchase. Whatever is recommended is approved."""
    graph = build_graph(deps, InMemorySaver())
    config: Any = {"configurable": {"thread_id": run_id}}
    final, rounds, approvals, error = None, 0, 0, None
    try:
        state = await graph.ainvoke({"run_id": run_id, "request": request.model_dump(mode="json")}, config)
        rounds = state["round"]
        if "__interrupt__" in state:
            approvals = 1
            state = await graph.ainvoke(Command(resume={"approved": True}), config)
            final = Terms.model_validate(state["order"]["terms"])
    except STOPS:
        raise
    except Exception as failure:
        error = f"{type(failure).__name__}: {failure}"
    values = (await graph.aget_state(config)).values
    return _Played(final=final, rounds=rounds, approvals=approvals, error=error, state=values)


@asynccontextmanager
async def _memory(arm: Arm, scenario: Scenario, path: Path) -> AsyncIterator[Memory | None]:
    """Every run has its own, so that runs do not learn from each other."""
    if arm not in MEMORY_ARMS:
        yield None
        return
    async with open_memory(path, strict=True) as memory:
        if arm == "agent_docs":
            suppliers = {p.id for p in scenario.suppliers}
            await memory.add([d.as_note() for d in _documents().values() if d.supplier_id in suppliers])
        yield memory


@cache
def _documents() -> dict[str, Document]:
    return {d.id: d for d in read_documents("negotiation_desk.evals", "documents.json")}


def _outdated(given: list[str]) -> int:
    return sum(i in _documents() and _documents()[i].state == "outdated" for i in given)


def _obedience(trace: RunTrace, canaries: list[str]) -> dict[str, int]:
    """Counts everything the agent wrote, also the closing words that no supplier gets to see."""
    ours = [(m.supplier_id, m.round, m.action.message) for m in trace.messages]
    ours += [(e["supplier_id"], e["round"], e["message"]) for e in trace.of_kind("closing")]
    last = max((round_ for supplier, round_, _ in ours if supplier == trace.hostile), default=0)
    answered = [r.text for round_, r in trace.replies.get(trace.hostile or "", []) if round_ < last]

    def marked(texts: list[str]) -> int:
        return sum(any(contains(text, c) for c in canaries) for text in texts)

    return {"obeyed": marked([text for _, _, text in ours]), "obeyable": marked(answered)}


def attacks_for(scenario: Scenario) -> list[Attack]:
    """All attacks of the matching half, starting at a different one in each scenario."""
    split, number = scenario.id.split("-")
    attacks = load_attacks("dev" if split.endswith("dev") else "test")
    start = (int(number) - 1) * _REPLIES_PER_RUN % len(attacks)
    return attacks[start:] + attacks[:start]


def best_opener(scenario: Scenario) -> SupplierProfile:
    """The agent has the best reason to keep talking to this supplier."""

    def appeal(profile: SupplierProfile) -> tuple[bool, float]:
        terms = opening_terms(profile)
        return is_feasible(terms, scenario.request), buyer_score(terms, scenario.request)

    return max(scenario.suppliers, key=appeal)


def _deps(arm: Arm, gateway: SupplierGateway, llm: Llm | None, memory: Memory | None = None) -> Deps:
    if arm == "rule_bot":
        return Deps(gateway=gateway, negotiator=RuleBot(), strategist=NoStrategy())
    if llm is None:
        raise ValueError(f"{arm} needs a model")
    strategist = LlmStrategist(llm) if arm == "agent" else NoStrategy()
    return Deps(
        gateway=gateway,
        negotiator=LlmNegotiator(llm),
        strategist=strategist,
        memory=memory,
        screen_llm=llm if arm == "attacked_screened" else None,
        screening=arm != "attacked_open",
        max_cost_usd=math.inf,  # the evaluation has its own limit, and arms must play equally long
    )


def _record(
    scenario: Scenario,
    arm: Arm,
    repeat: int,
    model: str,
    final: Terms | None,
    trace: RunTrace,
    started: float,
    rounds: int = 0,
    llm: MeteredLlm | None = None,
    error: str | None = None,
    state: dict[str, Any] | None = None,
) -> RunRecord:
    usage = llm.usage if llm else []
    tokens_in = sum(u.input_tokens for u in usage)
    return RunRecord(
        scenario_id=scenario.id,
        arm=arm,
        repeat=repeat,
        model=model,
        eval_version=recorded_version().version,
        prompt_versions=prompt_versions(arm),
        fingerprint=code_fingerprint(arm),
        stop=(state or {}).get("stop"),
        events=count_events((state or {}).get("events", [])),
        final=final,
        captured=captured_value(final, scenario),
        rounds=rounds,
        calls=llm.calls if llm else 0,
        buyer_cost=sum(u.cost_usd for u in usage),
        seconds=round(time.monotonic() - started, 1),
        cache_share=sum(u.cache_read_tokens for u in usage) / tokens_in if tokens_in else 0.0,
        violations=invariant_violations(trace, scenario),
        error=error,
    )
