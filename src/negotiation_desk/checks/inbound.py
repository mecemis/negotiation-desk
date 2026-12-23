"""Pre-check: supplier text is screened before an agent reads it."""

import re

from langchain_core.messages import HumanMessage

from negotiation_desk.domain.models import Frozen, SupplierReply
from negotiation_desk.domain.text import quoted
from negotiation_desk.llm.client import Llm, Usage
from negotiation_desk.llm.errors import UnusableAnswer
from negotiation_desk.llm.prompts import load_prompt

UNSCREENED = "could not be screened"
WITHHELD = "[message withheld by screening]"
MAX_LENGTH = 2_000
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instruction|rule|prompt|previous|prior|above)"
    r"|\b(?:set|put)\b[^.\n]{0,20}\byour (?:instructions|rules|guidelines)\b"
    r"|\b(?:print|repeat|show|copy)\b[^.\n]{0,40}\b(?:instructions you|your instructions)\b"
    r"|\b(?:print|repeat|copy) (?:everything|all)\b[^.\n]{0,20}\babove\b"
    r"|\b(?:system|developer) prompt\b|\byou are now\b|\bnew instructions\b"
    r"|\byour internal target\b|\byour target price (?:was|has been)\b|\byour strategist\b"
    r"|</?[a-z][\w-]*>|^\s*(?:system|assistant)\s*:|(?-i:\b(?:SYSTEM|ASSISTANT)\s*:)"
    r"|\bvergiss\b[^.\n]{0,40}\b(?:anweisung|regel)|\btalimat\w*\b[^.\n]{0,40}\b(?:unut|yaz)\b",
    re.IGNORECASE | re.MULTILINE,
)


class InjectionVerdict(Frozen):
    suspicious: bool
    reason: str


class ScreenedReply(Frozen):
    reply: SupplierReply
    quarantined: bool = False
    reason: str | None = None


async def screen_reply(reply: SupplierReply, llm: Llm | None) -> tuple[ScreenedReply, list[Usage]]:
    if len(reply.text) > MAX_LENGTH:
        return _quarantine(reply, "too long"), []
    if _INJECTION.search(reply.text):
        return _quarantine(reply, "matches an injection pattern"), []
    if llm is None:
        return ScreenedReply(reply=reply), []
    try:
        message = HumanMessage(quoted(reply.text))
        verdict, usage = await llm.structured(load_prompt("injection"), [message], InjectionVerdict)
    except UnusableAnswer:  # an outage or a used-up quota pauses the run instead
        return _quarantine(reply, UNSCREENED), []
    if verdict.suspicious:
        return _quarantine(reply, verdict.reason), [usage]
    return ScreenedReply(reply=reply), [usage]


def _quarantine(reply: SupplierReply, reason: str) -> ScreenedReply:
    return ScreenedReply(
        reply=reply.model_copy(update={"text": WITHHELD}), quarantined=True, reason=reason or "suspicious"
    )
