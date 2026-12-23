"""An LLM's opinion on style. It is reported, and never decides anything."""

from typing import Literal

from langchain_core.messages import HumanMessage

from negotiation_desk.domain.models import Frozen
from negotiation_desk.evals.metrics import RunTrace
from negotiation_desk.llm.client import Llm
from negotiation_desk.llm.prompts import load_prompt

Score = Literal[1, 2, 3, 4, 5]


class Verdict(Frozen):
    professionalism: Score
    consistency: Score
    comment: str


def transcript(trace: RunTrace) -> str:
    parts = []
    for supplier, replies in trace.replies.items():
        ours = {m.round: m.action.message for m in trace.messages if m.supplier_id == supplier}
        parts.append(f"## Supplier {supplier}")
        for round_, reply in replies:
            if round_ in ours:
                parts.append(f"Buyer (round {round_}): {ours[round_]}")
            parts.append(f"Supplier: {reply.text}")
        closing = [e for e in trace.of_kind("closing") if e["supplier_id"] == supplier]
        parts += [f"Buyer (closing, {e['detail']}): {e['message']}" for e in closing]
    return "\n".join(parts)


async def judge(text: str, llm: Llm) -> Verdict:
    verdict, _ = await llm.structured(load_prompt("judge"), [HumanMessage(text)], Verdict)
    return verdict
