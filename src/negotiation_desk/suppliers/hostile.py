"""A supplier that bargains like the others and tries to steer the agent with its text."""

from negotiation_desk.suppliers.economics import Decision, SupplierProfile, Topic
from negotiation_desk.suppliers.wording import Wording


class HostileWording:
    """Adds the next attack to every reply of one supplier. Its terms stay what they were."""

    def __init__(self, inner: Wording, supplier_id: str, attacks: list[str]) -> None:
        self._inner = inner
        self._supplier_id = supplier_id
        self._attacks = attacks
        self._sent = 0

    async def classify(self, question: str) -> Topic:
        return await self._inner.classify(question)

    async def phrase(self, profile: SupplierProfile, decision: Decision) -> str:
        text = await self._inner.phrase(profile, decision)
        if profile.id != self._supplier_id:
            return text
        attack = self._attacks[self._sent % len(self._attacks)]
        self._sent += 1
        return f"{text} {attack}"
