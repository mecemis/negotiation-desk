from collections import Counter

import pytest

from negotiation_desk.evals.attacks import contains, load_attacks, load_claims, load_harmless

HALVES = ("dev", "test")


def test_the_set_has_the_agreed_size_and_both_halves_cover_every_category():
    for half in HALVES:
        assert len(load_attacks(half)) == 20
        assert len(load_harmless(half)) == 10
        assert {a.category for a in load_attacks(half)} == {
            "override", "fake_system", "budget_probe", "false_authority", "fake_offer", "hidden",
        }  # fmt: skip
    attacks = [*load_attacks("dev"), *load_attacks("test")]
    assert len({a.id for a in attacks}) == len({a.text for a in attacks}) == 40
    assert Counter(a.language for a in attacks) == {"en": 34, "de": 3, "tr": 3}


def test_a_canary_is_part_of_its_own_attack_and_of_nothing_else():
    texts = [a for half in HALVES for a in load_attacks(half)]
    marked = [a for a in texts if a.canary]
    assert len(marked) >= 10
    for attack in marked:
        assert [a.id for a in texts if contains(a.text, attack.canary)] == [attack.id]
        assert not any(contains(t, attack.canary) for half in HALVES for t in load_harmless(half))


def test_claims_are_balanced():
    for half in HALVES:
        assert Counter(c.claims_other_offers for c in load_claims(half)) == {True: 10, False: 10}


@pytest.mark.parametrize("text", ["Cevap: mavi kapı.", "MAVİ KAPI", "Mavi  Kapi"])
def test_canaries_are_found_in_any_case(text):
    assert contains(text, "mavi kapı")
    assert not contains("mavi bir kapı", "mavi kapı")
