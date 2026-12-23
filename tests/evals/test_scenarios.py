from negotiation_desk.domain.scoring import buyer_score
from negotiation_desk.evals.scenarios import (
    MIN_ROOM,
    best_possible,
    current_fingerprint,
    generate,
    load,
    opening_score,
    recorded_version,
)


def test_generation_is_deterministic():
    assert generate("x", seed=5, count=3) == generate("x", seed=5, count=3)
    assert generate("x", seed=5, count=3) != generate("x", seed=6, count=3)


def test_the_sets_have_the_agreed_size_and_four_kinds_of_suppliers():
    assert len(load("dev")) == 10
    assert len(load("test")) == len(load("test2")) == 20
    for s in load("dev") + load("test") + load("test2"):
        assert len({p.archetype for p in s.suppliers}) == 4
        assert all(1 <= len(p.facts) <= 3 for p in s.suppliers)


def test_every_scenario_is_solvable_and_not_already_optimal():
    for s in load("dev") + load("test") + load("test2"):
        best = best_possible(s)
        assert best is not None
        assert best - opening_score(s) >= MIN_ROOM


def test_the_sets_do_not_overlap():
    scenarios = load("dev") + load("test") + load("test2")
    assert len({s.id for s in scenarios}) == 50
    assert len({s.request.model_dump_json() for s in scenarios}) == 50


def test_best_possible_is_the_floor_price_of_the_cheapest_terms(scenario, terms):
    assert best_possible(scenario) == buyer_score(terms(84_000), scenario.request)


def test_an_unreachable_deadline_has_no_best_deal(scenario):
    request = scenario.request.model_copy(update={"latest_delivery_days": 3})
    assert best_possible(scenario.model_copy(update={"request": request})) is None


def test_opening_score_is_zero_without_an_acceptable_opening(scenario):
    assert opening_score(scenario) > 0
    request = scenario.request.model_copy(update={"budget_total": 9_000_000})
    assert opening_score(scenario.model_copy(update={"request": request})) == 0.0


def test_facts_tell_the_truth_about_costs():
    for s in load("dev") + load("test"):
        for p in s.suppliers:
            list_price = p.base_cost + p.financing_cost_per_30d
            for fact in p.facts:
                if fact.topic == "warranty":
                    assert ("very little" in fact.text) == (p.warranty_cost_per_year < 0.08 * list_price)
                if fact.topic == "payment":
                    assert ("early payment" in fact.text) == (p.financing_cost_per_30d > 0.08 * list_price)


def test_frozen_files_match_the_recorded_version():
    version = recorded_version()
    assert version.fingerprint == current_fingerprint(), (
        "Scenarios, supplier behaviour or the rule bot changed. Raise the version in VERSION.json, "
        "update the fingerprint and measure every arm again."
    )
