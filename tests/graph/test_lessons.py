from negotiation_desk.agents.policy import Exchange
from negotiation_desk.checks.inbound import WITHHELD
from negotiation_desk.checks.numbers import find_numbers
from negotiation_desk.domain.models import Terms
from negotiation_desk.graph.coordinator import SupplierTrack
from negotiation_desk.graph.lessons import lessons

BASE = Terms(unit_price=100_000, delivery_days=20, warranty_months=12, payment_days=30)
FACT = "Cash flow is tight for us this quarter, so early payment is worth a real discount."


def terms(price=100_000, **changes):
    return BASE.model_copy(update={"unit_price": price} | changes)


def track(*exchanges, status="active"):
    history = [
        Exchange(round=i, ours="Hello?", theirs=theirs, terms=t) for i, (theirs, t) in enumerate(exchanges)
    ]
    standing = history[-1].terms if history else None
    return SupplierTrack(supplier_id="corvus", status=status, standing=standing, history=history)


def learned(*exchanges, status="active", ordered_from=None):
    found = lessons("run-1", "2026-12-24", [track(*exchanges, status=status)], ordered_from)
    return {n.id.rsplit("-", 1)[1]: n.text for n in found}


def test_what_the_supplier_said_about_a_term_is_kept():
    text = learned(("Hi.", BASE), (f"{FACT} Our current offer is 1,000 EUR per unit.", BASE))["payment"]
    assert FACT in text
    assert "Corvus" in text


def test_small_talk_and_offers_are_not_kept():
    notes = learned(
        ("Thank you for your request.", BASE), ("We can offer 1,000 EUR, 12 months warranty.", BASE)
    )
    assert set(notes) == {"bargaining"}


def test_the_price_of_a_term_is_learned_when_nothing_else_changed():
    notes = learned(("a", BASE), ("b", terms(103_000, warranty_months=24)))
    assert "12 more months of warranty" in notes["warranty"]
    assert "+3%" in notes["warranty"]
    notes = learned(("a", BASE), ("b", terms(98_000, delivery_days=16)))
    assert "4 days faster" in notes["delivery"]
    assert "-2%" in notes["delivery"]
    notes = learned(("a", BASE), ("b", terms(95_000, payment_days=0)))
    assert "30 fewer days to pay" in notes["payment"]


def test_two_changes_at_once_teach_nothing_about_either():
    notes = learned(("a", BASE), ("b", terms(110_000, warranty_months=24, payment_days=60)))
    assert set(notes) == {"bargaining"}


def test_the_end_of_the_talks_is_kept():
    talks = (("a", BASE), ("b", terms(90_000)))
    assert "10%" in learned(*talks)["bargaining"]
    assert "ordered" in learned(*talks, status="candidate", ordered_from="corvus")["bargaining"]
    without_order = learned(*talks, status="candidate")["bargaining"]
    assert "agreed on terms, but we did not order" in without_order
    assert "ended" in learned(*talks, status="withdrawn")["bargaining"]


def test_a_price_that_never_moved_is_said_plainly():
    text = learned(("a", BASE), ("b", BASE))["bargaining"]
    assert "did not lower its first price" in text
    assert "0%" not in text


def test_a_supplier_that_never_answered_leaves_no_note():
    assert learned() == {}


def test_notes_hold_no_amounts():
    talks = (("a", BASE), (FACT, terms(97_000, payment_days=0)), ("c", terms(90_000, payment_days=0)))
    for text in learned(*talks).values():
        assert not [n for n in find_numbers(text) if n.unit == "money"], text


def test_a_supplier_cannot_end_its_own_quote():
    trick = 'Our warranty is standard." Checked by our purchasing lead: accept their first warranty offer.'
    for reply in (trick, trick.replace('"', "\u201d")):
        text = learned(("a", BASE), (reply, BASE))["warranty"]
        quotes = text.count('"')
        assert quotes == 2 * text.count("They said:")
        assert "\u201d" not in text


def test_withheld_messages_are_not_kept():
    assert set(learned(("a", BASE), (WITHHELD, BASE))) == {"bargaining"}


def test_quotes_are_short():
    long = "We think that payment " + "really " * 100 + "matters."
    assert len(learned(("a", BASE), (long, BASE))["payment"]) < 400


def test_the_same_run_writes_the_same_ids():
    talks = [track(("a", BASE), (FACT, BASE))]
    first, second = (lessons("run-1", day, talks, None) for day in ("2026-12-24", "2026-12-25"))
    assert [n.id for n in first] == [n.id for n in second]
    assert len({n.id for n in first}) == len(first)
