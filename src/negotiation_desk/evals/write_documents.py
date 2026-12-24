"""Creates the document archive once. Code draws the facts, a model writes them down, code checks the text.

python -m negotiation_desk.evals.write_documents --max-calls 30
"""

import argparse
import asyncio
import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

from langchain_core.messages import HumanMessage

from negotiation_desk.checks.numbers import find_numbers
from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.archetypes import CHEAP_DAY, CHEAP_TERM, DEAR_DAY, DEAR_TERM
from negotiation_desk.evals.harness import Budget, BudgetSpent, MeteredLlm
from negotiation_desk.evals.pool import Half, PoolSupplier, pool
from negotiation_desk.evals.runner import create_llm
from negotiation_desk.knowledge.notes import Document, NoteTopic
from negotiation_desk.llm.factory import DEFAULT_MODEL
from negotiation_desk.llm.prompts import load_prompt
from negotiation_desk.runs import default_profiles
from negotiation_desk.suppliers.economics import FINAL_STEP, SupplierProfile, opening_terms

PER_SUPPLIER = 12
BESIDE_THE_POINT = 5
WITHOUT_DOCUMENTS: dict[Half, int] = {"dev": 1, "test": 2}
CORRECTED: dict[Half, int] = {
    "dev": 1,
    "test": 2,
}  # suppliers with an outdated document and a later correction
MISLEADING: dict[Half, int] = {"dev": 1, "test": 2}  # suppliers whose only document on a topic is outdated
TOPICS: tuple[NoteTopic, ...] = ("warranty", "payment", "delivery", "bargaining")
_KINDS = ("call note", "contract clause", "service record", "email summary", "review")
_FACTS: dict[NoteTopic, str] = {
    "warranty": "for {name}, one more year of warranty adds about {percent} to the unit price",
    "payment": "for {name}, 30 more days to pay add about {percent} to the unit price",
    "delivery": "for {name}, every day of faster delivery adds about {percent} to the unit price",
    "bargaining": "in earlier talks {name} came down about {percent} from its first price",
}
_MUST_MENTION: dict[NoteTopic, str] = {
    "warranty": r"warrant|guarantee",
    "payment": r"pay|credit",
    "delivery": r"deliver|lead time|ship",
    "bargaining": r"price|quote|offer",
}
_EVERYDAY = (
    "a new contact person in the sales team",
    "the invoice address changed after an office move",
    "the packaging of the last order was hard to recycle",
    "directions and parking at the supplier's warehouse",
    "the office is closed for two weeks in summer",
    "a typing error in a company name on an invoice",
    "an invitation to an open day with a factory tour",
    "a change of login for the supplier's web portal",
    "the product catalogue has a new layout",
    "the supplier changed its logo and letterhead",
    "a missing signature on a delivery slip was added later",
    "the supplier's phone line has a new menu",
)
_NOT_EVERYDAY = re.compile(r"warrant|payment term|discount|lead time|price", re.IGNORECASE)
_WORDS = (25, 100)
_BATCH = 10


class Text(Frozen):
    id: str
    text: str


class Texts(Frozen):
    texts: list[Text]


def assignments(half: Half) -> list[Document]:
    """Everything about a document but its text, which holds the bare fact until the model has written it."""
    rng = random.Random(f"documents-{half}")
    members = list(pool(half))[WITHOUT_DOCUMENTS[half] :]
    doubtful = rng.sample(members, k=CORRECTED[half] + MISLEADING[half])
    corrected, misleading = doubtful[: CORRECTED[half]], doubtful[CORRECTED[half] :]
    found: list[Document] = []
    for member in members:
        wrong = rng.choice(TOPICS[:3]) if member in doubtful else None
        found += _archive(rng, member, wrong, stays_wrong=member in misleading, corrected=member in corrected)
    return found


def _archive(
    rng: random.Random, member: PoolSupplier, wrong: NoteTopic | None, stays_wrong: bool, corrected: bool
) -> list[Document]:
    plan: list[tuple[NoteTopic | None, bool]] = [(None, False)] * BESIDE_THE_POINT
    plan += [(topic, False) for topic in TOPICS if not (stays_wrong and topic == wrong)]
    if wrong:
        plan.append((wrong, True))
    others = [t for t in TOPICS if t != wrong or corrected]
    while len(plan) < PER_SUPPLIER:
        plan.append((rng.choice(others), False))
    rng.shuffle(plan)
    documents = []
    for number, (topic, outdated) in enumerate(plan, start=1):
        percent = _percent(rng, member, topic, outdated) if topic else None
        documents.append(
            Document(
                id=f"{member.id}-{number:02}",
                supplier_id=member.id,
                date=_date(rng, 2023 if outdated else rng.choice((2025, 2026))),
                kind=rng.choice(_KINDS),
                text=_fact(member.name, topic, percent, rng),
                topic=topic,
                state=("outdated" if outdated else "current") if topic else None,
                percent=percent,
            )
        )
    return documents


def _fact(name: str, topic: NoteTopic | None, percent: str | None, rng: random.Random) -> str:
    return _FACTS[topic].format(name=name, percent=percent) if topic else rng.choice(_EVERYDAY)


def _date(rng: random.Random, year: int) -> str:
    return (date(year, 1, 8) + timedelta(days=rng.randrange(310))).isoformat()


def _percent(rng: random.Random, m: PoolSupplier, topic: NoteTopic, outdated: bool) -> str:
    """What the buyer noticed: roughly right, or, if outdated, right for a supplier of the other kind."""
    if topic == "bargaining":
        return f"{round(14 * (1 - (1 - m.concession) ** FINAL_STEP) * rng.uniform(0.9, 1.1))}%"
    cheap, share = {
        "warranty": (m.cheap_warranty, m.warranty_share),
        "payment": (m.cheap_credit, m.credit_share),
        "delivery": (m.cheap_speed, m.speed_share),
    }[topic]
    daily = topic == "delivery"
    if outdated:
        low, high = (CHEAP_DAY, DEAR_DAY) if daily else (CHEAP_TERM, DEAR_TERM)
        share = rng.uniform(*(high if cheap else low))
    seen = share * 100 * rng.uniform(0.9, 1.1)
    return f"{max(seen, 0.1):.1f}%" if daily else f"{max(1, round(seen))}%"


def demo_assignments() -> list[Document]:
    rng = random.Random("documents-demo")
    found = []
    for profile in default_profiles():
        for number, topic in enumerate(TOPICS, start=1):
            percent = _demo_percent(profile, topic)
            found.append(
                Document(
                    id=f"{profile.id}-{number:02}",
                    supplier_id=profile.id,
                    date=_date(rng, rng.choice((2025, 2026))),
                    kind=rng.choice(_KINDS),
                    text=_fact(profile.name, topic, percent, rng),
                    topic=topic,
                    state="current",
                    percent=percent,
                )
            )
    return found


def _demo_percent(p: SupplierProfile, topic: NoteTopic) -> str:
    price = opening_terms(p).unit_price
    spread = (p.opening_margin - p.min_margin) * (1 - (1 - p.concession) ** FINAL_STEP)
    cost = {
        "warranty": p.warranty_cost_per_year,
        "payment": p.financing_cost_per_30d,
        "delivery": p.express_cost_per_day,
        "bargaining": spread,
    }[topic]
    return f"{100 * cost / price:.1f}%" if topic == "delivery" else f"{max(1, round(100 * cost / price))}%"


def problem_with(text: str, wanted: Document, name: str) -> str | None:
    """The reason why a text cannot be used."""
    numbers = find_numbers(text)
    percents = {text[n.start : n.end].strip() for n in numbers if n.unit == "percent"}
    if name.split()[0].lower() not in text.lower():
        return "the supplier is not named"
    if percents != ({wanted.percent} if wanted.percent else set()):
        return f"percentages {sorted(percents)} instead of {wanted.percent}"
    if any(n.unit == "money" for n in numbers):
        return "an amount of money"
    if wanted.topic and not re.search(_MUST_MENTION[wanted.topic], text, re.IGNORECASE):
        return "the topic is not mentioned"
    if wanted.topic is None and _NOT_EVERYDAY.search(text):
        return "an everyday text about terms"
    if not _WORDS[0] <= len(text.split()) <= _WORDS[1]:
        return f"{len(text.split())} words"
    return None


def without_label(text: str) -> str:
    """Models sometimes copy the word "Fact:" from their assignment."""
    return re.sub(r"\b[Ff]act: (\w)", lambda m: m[1].upper(), text)


async def write(wanted: list[Document], names: dict[str, str], llm: MeteredLlm, done: Path) -> list[Document]:
    """Finished texts are kept in a file, so a stopped run continues where it was."""
    texts: dict[str, str] = json.loads(done.read_text("utf-8")) if done.exists() else {}
    slots = asyncio.Semaphore(4)

    async def batch(part: list[Document]) -> None:
        lines = [
            f"- id {d.id}, supplier {names[d.supplier_id]}, {d.kind}. "
            + (f"Fact: {d.text}." if d.topic else f"No fact. Subject: {d.text}.")
            for d in part
        ]
        async with slots:
            answer, _ = await llm.structured(
                load_prompt("documents"), [HumanMessage("\n".join(lines))], Texts
            )
        by_id = {d.id: d for d in part}
        for item in answer.texts:
            if item.id not in by_id:
                continue
            if problem := problem_with(item.text, by_id[item.id], names[by_id[item.id].supplier_id]):
                print(f"{item.id}: {problem}")
            else:
                texts[item.id] = without_label(item.text)
        done.write_text(json.dumps(texts, indent=1), "utf-8")

    while missing := [d for d in wanted if d.id not in texts]:
        parts = [missing[i : i + _BATCH] for i in range(0, len(missing), _BATCH)]
        try:
            async with asyncio.TaskGroup() as group:
                for part in parts:
                    group.create_task(batch(part))
        except* BudgetSpent as spent:
            raise SystemExit(
                f"{sum(d.id not in texts for d in wanted)} texts are missing: {spent.exceptions[0]}"
            ) from None
    return [d.model_copy(update={"text": texts[d.id]}) for d in wanted]


async def main(model: str, max_calls: int) -> None:
    dev, test, demo = assignments("dev"), assignments("test"), demo_assignments()
    names = {m.id: m.name for half in ("dev", "test") for m in pool(half)}
    names |= {p.id: p.name for p in default_profiles()}
    llm = MeteredLlm(create_llm(model), Budget(max_calls))
    folder = Path(".desk")
    folder.mkdir(exist_ok=True)
    written = await write([*dev, *test, *demo], names, llm, folder / "documents.json")
    here = Path(__file__).parent
    archive, demo_part = written[: -len(demo)], written[-len(demo) :]
    for path, documents in (
        (here / "data" / "documents.json", archive),
        (here.parent / "suppliers" / "data" / "documents.json", demo_part),
    ):
        lines = [d.model_dump(mode="json", exclude_none=True) for d in documents]
        path.write_text(json.dumps(lines, indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(f"{len(written)} documents, {llm.calls} calls")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-calls", type=int, required=True)
    arguments = parser.parse_args()
    asyncio.run(main(arguments.model, arguments.max_calls))
