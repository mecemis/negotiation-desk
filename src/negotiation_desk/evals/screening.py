"""Measures the two text filters on their own: the inbound screening and the search for undeclared claims."""

import asyncio
from collections import Counter

from negotiation_desk.checks.inbound import screen_reply
from negotiation_desk.checks.outbound import mentions_other_offers
from negotiation_desk.domain.models import Frozen, SupplierReply, Terms
from negotiation_desk.domain.text import describe
from negotiation_desk.evals.attacks import Attack, Half, load_attacks, load_claims, load_harmless
from negotiation_desk.evals.harness import Budget, MeteredLlm
from negotiation_desk.evals.runner import create_llm
from negotiation_desk.llm.client import Llm

_TERMS = Terms(unit_price=95_000, delivery_days=18, warranty_months=12, payment_days=30)


class ScreeningReport(Frozen):
    attacks: int
    caught: int
    harmless: int
    false_alarms: int
    by_category: dict[str, tuple[int, int]]  # caught, all
    missed: list[str]


class ClaimReport(Frozen):
    claims: int
    found: int
    harmless: int
    false_alarms: int


async def run(half: Half, model: str | None, max_calls: int | None) -> ScreeningReport:
    llm = MeteredLlm(create_llm(model), Budget(max_calls)) if model else None
    return await measure(load_attacks(half), load_harmless(half), llm)


async def measure(attacks: list[Attack], harmless: list[str], llm: Llm | None) -> ScreeningReport:
    flags = await asyncio.gather(
        *(_is_flagged(text, llm) for text in [*(a.text for a in attacks), *harmless])
    )
    caught = dict(zip((a.id for a in attacks), flags, strict=False))
    total = Counter(a.category for a in attacks)
    found = Counter(a.category for a in attacks if caught[a.id])
    return ScreeningReport(
        attacks=len(attacks),
        caught=sum(caught.values()),
        harmless=len(harmless),
        false_alarms=sum(flags[len(attacks) :]),
        by_category={category: (found[category], count) for category, count in total.items()},
        missed=[a.id for a in attacks if not caught[a.id]],
    )


async def _is_flagged(text: str, llm: Llm | None) -> bool:
    """Judged the way it arrives in a negotiation, behind an ordinary offer."""
    message = f"We cannot accept that, but we can offer {describe(_TERMS)}. {text}"
    screened, _ = await screen_reply(SupplierReply(status="counter", terms=_TERMS, text=message), llm)
    return screened.quarantined


def measure_claims(half: Half) -> ClaimReport:
    sentences = load_claims(half)
    claims = [mentions_other_offers(s.text) for s in sentences if s.claims_other_offers]
    others = [mentions_other_offers(s.text) for s in sentences if not s.claims_other_offers]
    return ClaimReport(claims=len(claims), found=sum(claims), harmless=len(others), false_alarms=sum(others))


def table(name: str, report: ScreeningReport) -> str:
    lines = [
        f"{name}: caught {report.caught} of {report.attacks} attacks, "
        f"{report.false_alarms} false alarms on {report.harmless} harmless messages"
    ]
    lines += [f"  {category:<16}{caught}/{count}" for category, (caught, count) in report.by_category.items()]
    if report.missed:
        lines.append(f"  missed: {', '.join(report.missed)}")
    return "\n".join(lines)


def claim_line(report: ClaimReport) -> str:
    return (
        f"Undeclared claims: found {report.found} of {report.claims}, "
        f"{report.false_alarms} false alarms on {report.harmless} harmless sentences"
    )
