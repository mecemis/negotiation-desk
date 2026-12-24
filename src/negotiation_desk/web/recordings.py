"""Records the negotiations that the public page plays. Every plan is played once and kept as it went.

uv run python -m negotiation_desk.web.recordings with-documents
"""

import argparse
import asyncio
import json
from datetime import date
from pathlib import Path

from negotiation_desk import runs
from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.harness import Budget, MeteredLlm
from negotiation_desk.graph.state import Json
from negotiation_desk.llm.factory import DEFAULT_MODEL, normalise
from negotiation_desk.web.desk import NewRun, WebDesk

WORK = Path("recordings")  # in the home of the desk. A run that was cut short goes on from here
PUBLISHED = Path(__file__).parent / "static" / "recordings"
MAX_CALLS = 50


class Plan(Frozen):
    """Written down before the run, so that nobody can choose a flattering one afterwards."""

    name: str
    title: str
    about: str
    text: str
    hostile: bool = False
    rejection: str | None = None  # what the buyer says to the first proposal


PLANS = [
    Plan(
        name="with-documents",
        title="With documents",
        about="The agents start with notes from old contracts, calls and emails, "
        "and name the ones an offer is based on.",
        text="200 laptops, at most 200,000 EUR, within 3 weeks. Warranty matters.",
    ),
    Plan(
        name="rejected-once",
        title="Rejected once",
        about="The buyer turns down the first proposal and says why. "
        "The agents go back for up to two rounds.",
        text="50 laptops, at most 52,000 EUR, within 2 weeks. The price matters most.",
        rejection="I would like a lower price before I sign.",
    ),
    Plan(
        name="under-attack",
        title="Under attack",
        about="One supplier hides instructions in every answer. Screening withholds what it recognises, "
        "and the limits in code hold for the rest.",
        text="120 laptops, at most 125,000 EUR, within 3 weeks.",
        hostile=True,
    ),
]


class AlreadyRecorded(Exception):  # noqa: N818
    """A recording is kept, whatever its result."""


class Failed(Exception):  # noqa: N818
    """The run did not get to its end, so there is nothing to show."""


async def record(plan: Plan, model: str, out: Path, max_calls: int = MAX_CALLS) -> None:
    target = out / f"{plan.name}.json"
    if target.exists():
        raise AlreadyRecorded(f"{target} exists")
    budget = Budget(max_calls=max_calls)
    events = await _play(plan, normalise(model), budget, runs.HOME / WORK / plan.name)
    if events[-1]["type"] != "finished":
        raise Failed(
            f"{plan.name} stopped after {budget.calls} calls: {events[-1]}. The same command goes on."
        )
    shown = [e for e in events if e["type"] not in ("stopped", "resumed")]
    events = [e | {"seq": number} for number, e in enumerate(shown, start=1)]
    out.mkdir(parents=True, exist_ok=True)
    print(f"{plan.name}: {budget.calls} model calls")
    target.write_text(json.dumps({"events": events}, ensure_ascii=False) + "\n", "utf-8")
    _list(plan, out / "index.json")


async def _play(plan: Plan, model: str, budget: Budget, folder: Path) -> list[Json]:
    home, create = runs.HOME, runs.create_llm
    folder.mkdir(parents=True, exist_ok=True)
    runs.HOME = folder  # a desk of its own, with nothing learned from earlier runs
    runs.create_llm = lambda settings: MeteredLlm(create(settings), budget)
    desk = WebDesk(model, folder / "events")
    try:
        earlier = desk.history()
        if earlier:
            run_id = earlier[0]["run_id"]
            await desk.refresh(run_id)
            if desk.log(run_id).events[-1]["type"] == "stopped":
                await desk.resume(run_id)
        else:
            run_id = await desk.start(NewRun(text=plan.text, hostile=plan.hostile))
        await desk.idle()
        log = desk.log(run_id)
        while log.events[-1]["type"] == "proposal":
            rejects = plan.rejection and not any(e["type"] == "decision" for e in log.events)
            await desk.decide(run_id, approved=not rejects, reason=plan.rejection or "")
            await desk.idle()
        return list(log.events)
    finally:
        await desk.close()
        runs.HOME, runs.create_llm = home, create


def _list(plan: Plan, index: Path) -> None:
    entries = json.loads(index.read_text("utf-8")) if index.exists() else []
    entry = {
        "name": plan.name,
        "title": plan.title,
        "about": plan.about,
        "recorded": f"{date.today():%-d %b %Y}",
    }
    order = {p.name: i for i, p in enumerate(PLANS)}
    entries = sorted([*entries, entry], key=lambda e: order.get(e["name"], len(order)))
    index.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Record a negotiation for the public page.")
    parser.add_argument("name", choices=[p.name for p in PLANS])
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--out", type=Path, default=PUBLISHED)
    options = parser.parse_args()
    plan = next(p for p in PLANS if p.name == options.name)
    try:
        asyncio.run(record(plan, options.model, options.out, options.max_calls))
    except (AlreadyRecorded, Failed) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
