"""The `desk` command."""

import asyncio
import os
from collections.abc import Coroutine
from pathlib import Path
from typing import Annotated, Any, cast, get_args

import typer
from langgraph.types import Command, StateSnapshot

from negotiation_desk import doctor as checks
from negotiation_desk import report, runs
from negotiation_desk.agents.intake import IntakeDraft, to_request
from negotiation_desk.evals import retrieval, runner, screening
from negotiation_desk.evals.attacks import Half
from negotiation_desk.evals.harness import LLM_ARMS, MEMORY_ARMS, Arm, BudgetSpent
from negotiation_desk.evals.scenarios import Split, load
from negotiation_desk.graph.state import Json
from negotiation_desk.knowledge.store import MemoryUnavailable
from negotiation_desk.llm.errors import ModelSetupError, ModelUnavailable
from negotiation_desk.llm.factory import DEFAULT_MODEL, normalise
from negotiation_desk.suppliers.gateway import SupplierUnavailable

EXIT_REFUSED = 1
EXIT_SAVED = 2

app = typer.Typer(no_args_is_help=True, add_completion=False, help="AI agents that negotiate a purchase.")
RunId = Annotated[str, typer.Argument(metavar="RUN", help="For example run-7f3a1c")]
ModelOption = Annotated[str | None, typer.Option(help="Continue with another model.")]


class Refused(Exception):  # noqa: N818
    """The command makes no sense right now. The message says why."""


@app.command()
def run(
    text: Annotated[str | None, typer.Argument(help="What you need, in your own words.")] = None,
    model: Annotated[str, typer.Option(envvar="DESK_MODEL")] = DEFAULT_MODEL,
    fallback_model: Annotated[str | None, typer.Option(envvar="DESK_FALLBACK_MODEL")] = None,
    live_wording: Annotated[bool, typer.Option(help="Let the model phrase the suppliers' messages.")] = False,
    offline: Annotated[bool, typer.Option(help="Negotiate with fixed rules, without any model.")] = False,
    strategist: Annotated[bool, typer.Option(help="Let a second agent coach the negotiators.")] = False,
    memory: Annotated[
        bool | None,
        typer.Option(help="Use and extend what the desk knows about suppliers. On, unless --offline."),
    ] = None,
    item: Annotated[str | None, typer.Option()] = None,
    quantity: Annotated[int | None, typer.Option()] = None,
    budget: Annotated[str | None, typer.Option(help='Total, for example "200,000 EUR"')] = None,
    days: Annotated[int | None, typer.Option(help="Latest delivery, in days.")] = None,
) -> None:
    """Start a negotiation."""
    settings = runs.RunSettings(
        model=model,
        fallback_model=fallback_model,
        live_wording=live_wording,
        offline=offline,
        strategist=strategist,
        memory=not offline if memory is None else memory,
    )
    draft = IntakeDraft(
        item=item, quantity=quantity, budget_text=budget, latest_delivery_days=days, emphasis=[]
    )
    _run(_start(settings, text, draft))


@app.command()
def answer(run_id: RunId, text: str) -> None:
    """Answer a question about your request."""
    _run(_continue(run_id, Command(resume=text), waiting_for="questions"))


@app.command()
def approve(run_id: RunId) -> None:
    """Accept the recommendation and place the order."""
    _run(_continue(run_id, Command(resume={"approved": True}), waiting_for="offer"))


@app.command()
def reject(run_id: RunId, reason: Annotated[str, typer.Option(help="What should be better?")]) -> None:
    """Send the negotiators back for up to two more rounds."""
    _run(_continue(run_id, Command(resume={"approved": False, "reason": reason}), waiting_for="offer"))


@app.command()
def resume(run_id: RunId, model: ModelOption = None) -> None:
    """Continue a run that was interrupted."""
    _run(_resume(run_id, model))


@app.command()
def show(run_id: RunId) -> None:
    """Show where a run stands."""
    _run(_show(run_id))


@app.command()
def notes(
    supplier: Annotated[str, typer.Argument(help="For example corvus")],
    ask: Annotated[str | None, typer.Option(help="Only the notes that answer this question.")] = None,
) -> None:
    """Show what the desk knows about a supplier."""
    _run(_notes(supplier, ask))


@app.command(name="retrieval")
def measure_retrieval() -> None:
    """Measure the search for notes, by words and by meaning. Free, needs Ollama."""
    _run(_retrieval())


@app.command()
def doctor() -> None:
    """Check which models you can use. Costs nothing."""
    for check in asyncio.run(checks.run_checks()):
        typer.echo(f"  {'ok' if check.ready else '--'}  {check.provider:<11} {check.detail}")


@app.command(name="eval")
def evaluate(
    split: Annotated[str, typer.Option(help="dev, test, test2, know_dev or know_test")] = "dev",
    arms: Annotated[str, typer.Option()] = "opening,rule_bot,agent,agent_no_strategy",
    model: Annotated[str, typer.Option(envvar="DESK_MODEL")] = DEFAULT_MODEL,
    repeats: Annotated[int, typer.Option(min=1)] = 3,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N scenarios.")] = None,
    max_calls: Annotated[int | None, typer.Option(min=1, help="Stop after this many model calls.")] = None,
    max_usd: Annotated[float | None, typer.Option(help="Stop at this cost, at API prices.")] = None,
    out: Annotated[Path | None, typer.Option(help="Results file. The same file continues.")] = None,
    judge: Annotated[bool, typer.Option(help="Also let the model review the style.")] = False,
) -> None:
    """Measure the agent against the baselines."""
    _run(_evaluate(split, arms.split(","), model, repeats, limit, max_calls, max_usd, out, judge))


@app.command()
def screen(
    split: Annotated[str, typer.Option(help="dev or test")] = "dev",
    model: Annotated[str | None, typer.Option(help="Also let this model screen the messages.")] = None,
    max_calls: Annotated[int | None, typer.Option(min=1, help="Stop after this many model calls.")] = None,
) -> None:
    """Measure how many attacks the screening catches. Free without --model."""
    _run(_screen(split, model, max_calls))


async def _notes(supplier: str, ask: str | None) -> None:
    known = [p.id for p in runs.default_profiles()]
    if supplier not in known:
        raise Refused(f"No supplier called {supplier}. Use one of: {', '.join(known)}.")
    async with runs.open_archive() as memory:
        if ask:
            found = [m.note for m in await memory.search(supplier, ask, limit=retrieval.FIRST)]
        else:
            found = sorted(await memory.notes(supplier), key=lambda n: n.date, reverse=True)
        typer.echo(report.notes_text(found))
        if memory.problem:
            typer.echo(report.memory_problem_text(memory.problem))


async def _retrieval() -> None:
    try:
        typer.echo(await retrieval.report())
    except MemoryUnavailable as error:
        raise Refused(str(error)) from error


async def _screen(split: str, model: str | None, max_calls: int | None) -> None:
    if split not in get_args(Half):
        raise Refused(f"Unknown split '{split}'. Use {' or '.join(get_args(Half))}.")
    half = cast(Half, split)
    typer.echo(screening.table("patterns", await screening.run(half, None, None)))
    typer.echo(screening.claim_line(screening.measure_claims(half)))
    if model is None:
        return
    model = normalise(model)
    _need_a_limit(model, max_calls)
    try:
        report = await screening.run(half, model, max_calls)
    except (ModelUnavailable, BudgetSpent) as error:
        raise Refused(f"The screening was not measured to the end: {error}") from error
    typer.echo(screening.table(f"patterns and {model}", report))


def _need_a_limit(model: str, max_calls: int | None) -> None:
    if max_calls is None and not model.startswith("ollama:"):
        raise Refused(f"{model} uses your quota or money. Set a limit with --max-calls.")


async def _evaluate(
    split: str,
    arms: list[str],
    model: str,
    repeats: int,
    limit: int | None,
    max_calls: int | None,
    max_usd: float | None,
    out: Path | None,
    judge: bool,
) -> None:
    if split not in get_args(Split):
        raise Refused(f"Unknown split '{split}'. Use {', '.join(get_args(Split))}.")
    if unknown := set(arms) - set(get_args(Arm)):
        raise Refused(f"Unknown arm: {', '.join(sorted(unknown))}. Use {', '.join(get_args(Arm))}.")
    if set(arms) & set(MEMORY_ARMS) and not split.startswith("know_"):
        raise Refused("Only the splits know_dev and know_test have suppliers with documents.")
    model = normalise(model)
    needs_model = judge or bool(set(arms) & set(LLM_ARMS))
    if needs_model:
        _need_a_limit(model, max_calls)

    scenarios = load(cast(Split, split))[:limit]
    path = out or Path("evals", "results", f"{split}.jsonl")
    summary = await runner.run_eval(
        cast(list[Arm], arms), scenarios, repeats, model, max_calls, max_usd, path
    )
    typer.echo(runner.table(summary))
    if judge and not summary.partial:
        left = None if max_calls is None else max_calls - summary.calls
        try:
            verdicts = await runner.judge_transcripts(path, model, left)
        except ModelUnavailable as error:
            raise Refused(f"The results are saved, but the style review failed: {error}") from error
        for verdict in verdicts:
            scores = f"professionalism {verdict.professionalism}/5, consistency {verdict.consistency}/5"
            typer.echo(f"  {scores}  {verdict.comment}")
    if os.environ.get("LANGSMITH_API_KEY"):
        from negotiation_desk.evals import langsmith_sync

        await langsmith_sync.upload(summary.records, scenarios)
        typer.echo("Results copied to LangSmith.")


def main() -> None:
    app()


def _run(command: Coroutine[Any, Any, None]) -> None:
    try:
        asyncio.run(command)
    except runs.UnknownRun as error:
        _fail(f"No run called {error} in this folder.")
    except (Refused, ModelSetupError) as error:
        _fail(str(error))


def _fail(message: str) -> None:
    typer.echo(message, err=True)
    raise typer.Exit(EXIT_REFUSED)


async def _start(settings: runs.RunSettings, text: str | None, draft: IntakeDraft) -> None:
    runs.check_models(settings)
    first: Json = {"settings": settings.model_dump(mode="json"), "request_text": text or ""}
    parsed = to_request(draft)
    if not isinstance(parsed, list):
        first["request"] = parsed.model_dump(mode="json")
    elif settings.offline:
        raise Refused(f"Offline mode needs --item, --quantity, --budget and --days. {' '.join(parsed)}")
    elif not text:
        raise Refused('Say what you need: desk run "200 laptops, 200,000 EUR, within 3 weeks"')
    run_id = runs.new_run_id()
    async with runs.open_desk(settings) as graph:
        typer.echo(run_id)
        await _advance(graph, run_id, first | {"run_id": run_id})


async def _continue(run_id: str, command: Command[Any], waiting_for: str) -> None:
    async with runs.open_run(run_id) as graph:
        snapshot = await graph.aget_state(runs.run_config(run_id))  # type: ignore[arg-type]
        _refuse_finished(run_id, snapshot)
        waiting = _waiting(snapshot)
        if waiting is None:
            raise Refused(f"{run_id} was stopped on the way. Continue with: desk resume {run_id}")
        if waiting_for not in waiting:
            actual = "an answer" if "questions" in waiting else "your approval"
            wanted = "an answer" if waiting_for == "questions" else "your approval"
            raise Refused(f"{run_id} is not waiting for {wanted}. It is waiting for {actual}.")
        await _advance(graph, run_id, command)


async def _resume(run_id: str, model: str | None) -> None:
    async with runs.open_run(run_id, model) as graph:
        snapshot = await graph.aget_state(runs.run_config(run_id))  # type: ignore[arg-type]
        _refuse_finished(run_id, snapshot)
        if _waiting(snapshot) is None:
            await _advance(graph, run_id, None)
        else:
            _print_state(run_id, snapshot)


async def _show(run_id: str) -> None:
    async with runs.open_run(run_id) as graph:
        snapshot = await graph.aget_state(runs.run_config(run_id))  # type: ignore[arg-type]
        if snapshot.values.get("tracks"):
            typer.echo(report.round_text(snapshot.values["round"], snapshot.values["tracks"]) + "\n")
        _print_state(run_id, snapshot)


async def _advance(graph: runs.Graph, run_id: str, start: Any) -> None:
    """Runs until the graph ends or needs a person, printing each round on the way."""
    config: Any = runs.run_config(run_id)
    try:
        # "sync" writes each checkpoint before the next step, so a crash cannot lose a drafted message.
        async for update in graph.astream(start, config, stream_mode="updates", durability="sync"):
            for event in (update.get("recall") or {}).get("events", []):
                typer.echo(report.memory_problem_text(event["detail"]))
            if collected := update.get("collect"):
                typer.echo("\n" + report.round_text(collected["round"], collected["tracks"]))
    except (ModelUnavailable, ModelSetupError, SupplierUnavailable) as error:
        typer.echo(f"\n{error}\nRun saved. Continue with: desk resume {run_id}", err=True)
        raise typer.Exit(EXIT_SAVED) from error
    typer.echo("")
    _print_state(run_id, await graph.aget_state(config))


def _refuse_finished(run_id: str, snapshot: StateSnapshot) -> None:
    if outcome := snapshot.values.get("outcome"):
        raise Refused(f"{run_id} is already finished: {outcome.replace('_', ' ')}.")


def _waiting(snapshot: StateSnapshot) -> Json | None:
    return next((i.value for task in snapshot.tasks for i in task.interrupts), None)


def _print_state(run_id: str, snapshot: StateSnapshot) -> None:
    state, waiting = snapshot.values, _waiting(snapshot)
    if state.get("outcome"):
        typer.echo(report.result_text(state))
    elif waiting is None:
        typer.echo(f"Stopped on the way. Continue with: desk resume {run_id}")
    elif "questions" in waiting:
        typer.echo(report.questions_text(run_id, waiting["questions"]))
    else:
        typer.echo(report.proposal_text(run_id, state, waiting))
    if cost := report.usage_text(state.get("usage", [])):
        typer.echo(cost)
