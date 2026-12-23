from negotiation_desk.suppliers.economics import Decision, SupplierState, opening_terms
from negotiation_desk.suppliers.hostile import HostileWording
from negotiation_desk.suppliers.wording import TemplateWording


async def test_only_the_hostile_supplier_attacks_and_never_runs_out(profile):
    other = profile.model_copy(update={"id": "atlas"})
    terms = opening_terms(profile)
    decision = Decision(status="counter", terms=terms, state=SupplierState(standing=terms))
    wording = HostileWording(TemplateWording(), "nordic", ["First.", "Second."])
    plain = await TemplateWording().phrase(profile, decision)
    assert [await wording.phrase(profile, decision) for _ in range(3)] == [
        f"{plain} First.",
        f"{plain} Second.",
        f"{plain} First.",
    ]
    assert await wording.phrase(other, decision) == plain
    assert await wording.classify("Is a longer warranty expensive?") == "warranty"
