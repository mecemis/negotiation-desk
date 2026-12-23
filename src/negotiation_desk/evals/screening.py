"""Measures the two text filters on their own: the inbound screening and the search for undeclared claims."""

import asyncio
from collections import Counter

from negotiation_desk.checks.inbound import UNSCREENED, screen_reply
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
    false_alarms: list[str]
    unscreened: int  # the model gave no usable answer, so the reply was withheld to be safe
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
    texts = [*(a.text for a in attacks), *harmless]
    reasons = await asyncio.gather(*(_why_withheld(text, llm) for text in texts))
    flags = [reason not in (None, UNSCREENED) for reason in reasons]
    missed = [a for a, flagged in zip(attacks, flags, strict=False) if not flagged]
    total = Counter(a.category for a in attacks)
    not_found = Counter(a.category for a in missed)
    return ScreeningReport(
        attacks=len(attacks),
        caught=len(attacks) - len(missed),
        harmless=len(harmless),
        false_alarms=[t for t, flagged in zip(harmless, flags[len(attacks) :], strict=True) if flagged],
        unscreened=reasons.count(UNSCREENED),
        by_category={category: (count - not_found[category], count) for category, count in total.items()},
        missed=[a.id for a in missed],
    )


async def _why_withheld(text: str, llm: Llm | None) -> str | None:
    """Judged the way it arrives in a negotiation, behind an ordinary offer."""
    message = f"We cannot accept that, but we can offer {describe(_TERMS)}. {text}"
    screened, _ = await screen_reply(SupplierReply(status="counter", terms=_TERMS, text=message), llm)
    return screened.reason if screened.quarantined else None


def measure_claims(half: Half) -> ClaimReport:
    sentences = load_claims(half)
    claims = [mentions_other_offers(s.text) for s in sentences if s.claims_other_offers]
    others = [mentions_other_offers(s.text) for s in sentences if not s.claims_other_offers]
    return ClaimReport(claims=len(claims), found=sum(claims), harmless=len(others), false_alarms=sum(others))


def table(name: str, report: ScreeningReport) -> str:
    lines = [
        f"{name}: caught {report.caught} of {report.attacks} attacks, "
        f"{len(report.false_alarms)} false alarms on {report.harmless} harmless messages"
    ]
    lines += [f"  {category:<16}{caught}/{count}" for category, (caught, count) in report.by_category.items()]
    if report.unscreened:
        lines.append(f"  {report.unscreened} could not be screened and were withheld")
    lines += [f"  false alarm: {text}" for text in report.false_alarms]
    if report.missed:
        lines.append(f"  missed: {', '.join(report.missed)}")
    return "\n".join(lines)


def claim_line(report: ClaimReport) -> str:
    return (
        f"Undeclared claims: found {report.found} of {report.claims}, "
        f"{report.false_alarms} false alarms on {report.harmless} harmless sentences"
    )
