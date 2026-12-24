from negotiation_desk.evals.pool import pool
from negotiation_desk.evals.scenarios import MIN_ROOM, best_possible, load, opening_score

SPLITS = {"know_dev": "dev", "know_test": "test"}


def test_the_two_pools_share_no_supplier():
    dev, test = pool("dev"), pool("test")
    assert (len(dev), len(test)) == (6, 12)
    assert len({s.id for s in dev + test}) == len({s.name for s in dev + test}) == 18


def test_each_half_has_cheap_and_dear_suppliers_for_every_term():
    for half in ("dev", "test"):
        for trait in ("cheap_warranty", "cheap_credit", "cheap_speed"):
            share = sum(getattr(s, trait) for s in pool(half)) / len(pool(half))
            assert 0.3 <= share <= 0.7, (half, trait)


def test_a_supplier_keeps_its_character_in_every_scenario():
    for split, half in SPLITS.items():
        members = {s.id: s for s in pool(half)}
        for scenario in load(split):
            assert len({p.id for p in scenario.suppliers}) == 4
            for p in scenario.suppliers:
                member = members[p.id]
                price = p.warranty_cost_per_year / member.warranty_share
                assert abs(p.financing_cost_per_30d / price - member.credit_share) < 0.001
                assert abs(p.express_cost_per_day / price - member.speed_share) < 0.001


def test_every_supplier_is_met():
    for split, half in SPLITS.items():
        assert {p.id for s in load(split) for p in s.suppliers} == {s.id for s in pool(half)}


def test_the_earlier_purchase_differs_and_is_solvable_too():
    for split in SPLITS:
        for scenario in load(split):
            assert scenario.earlier is not None
            assert scenario.earlier.item == scenario.request.item
            assert scenario.earlier != scenario.request
            earlier = scenario.model_copy(update={"request": scenario.earlier})
            for s in (scenario, earlier):
                best = best_possible(s)
                assert best is not None
                assert best - opening_score(s) >= MIN_ROOM
