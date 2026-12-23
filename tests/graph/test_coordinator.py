import pytest

from negotiation_desk.domain.models import Terms
from negotiation_desk.graph.coordinator import (
    SupplierTrack,
    apply_results,
    best_offer,
    no_deal_reason,
    stop_reason,
)
from tests.fakes import usage

FAIR = Terms(unit_price=95_000, delivery_days=15, warranty_months=12, payment_days=30)
LATE = FAIR.model_copy(update={"delivery_days": 40, "unit_price": 70_000})
DEAR = FAIR.model_copy(update={"unit_price": 130_000})


def track(supplier_id="nordic", status="active", standing=FAIR, missed=0) -> SupplierTrack:
    return SupplierTrack(supplier_id=supplier_id, status=status, standing=standing, missed=missed)


def result(outcome, terms=None, round_=1, supplier_id="nordic"):
    exchange = None
    if terms:
        exchange = {"round": round_, "ours": "a", "theirs": "b", "terms": terms.model_dump()}
    return {
        "supplier_id": supplier_id,
        "round": round_,
        "outcome": outcome,
        "terms": terms.model_dump() if terms else None,
        "exchange": exchange,
        "usage": [],
        "events": [],
    }


def state(tracks, **changes):
    base = {"round": 2, "max_rounds": 6, "best_scores": [0.1, 0.2, 0.3], "usage": []}
    return base | {"tracks": [t.model_dump(mode="json") for t in tracks]} | changes


CHEAP_CALL = usage(0.001).model_dump(mode="json")
DEAR_CALL = usage(0.5).model_dump(mode="json")


@pytest.mark.parametrize(
    ("tracks", "changes", "expected"),
    [
        ([track()], {}, None),
        ([track()], {"round": 6}, "rounds"),
        ([track(status="candidate"), track("atlas", "withdrawn")], {}, "settled"),
        ([track(status="withdrawn"), track("atlas", "dropped")], {}, "no_suppliers"),
        ([track()], {"best_scores": [0.1, 0.3, 0.3, 0.3]}, "no_progress"),
        ([track()], {"best_scores": [0.3, 0.3]}, None),
        ([track()], {"best_scores": [0.3, 0.3, 0.31]}, None),
        ([track()], {"best_scores": [None, None, None]}, None),
        ([track()], {"usage": [CHEAP_CALL] * 80}, "cost"),
        ([track()], {"usage": [CHEAP_CALL] * 79}, None),
        ([track()], {"usage": [DEAR_CALL]}, "cost"),
    ],
)
def test_stop_reason(tracks, changes, expected):
    assert stop_reason(state(tracks, **changes)) == expected


def test_supplier_is_dropped_after_two_missed_rounds_in_a_row(request_):
    def play(*outcomes):
        tracks = [track()]
        for outcome in outcomes:
            terms = FAIR if outcome == "replied" else None
            tracks = apply_results(tracks, [result(outcome, terms)], request_)
        return tracks[0]

    assert play("missed").status == "active"
    assert play("missed", "missed").status == "dropped"
    assert play("missed", "replied", "missed").status == "active"


def test_results_update_only_their_own_supplier(request_):
    better = FAIR.model_copy(update={"unit_price": 90_000})
    tracks = [track(), track("atlas")]
    nordic, atlas = apply_results(tracks, [result("accepted", better)], request_)
    assert (nordic.status, nordic.standing) == ("candidate", better)
    assert nordic.history[-1].terms == better
    assert atlas == tracks[1]


def test_an_earlier_better_offer_stays_on_the_table(request_):
    worse = FAIR.model_copy(update={"unit_price": 99_000})
    updated = apply_results([track()], [result("replied", worse)], request_)[0]
    assert updated.standing == FAIR
    assert updated.history[-1].terms == worse


def test_latest_offer_counts_while_none_is_acceptable(request_):
    assert apply_results([track(standing=LATE)], [result("replied", DEAR)], request_)[0].standing == DEAR


def test_best_offer_ignores_unacceptable_and_closed_suppliers(request_):
    cheap = FAIR.model_copy(update={"unit_price": 80_000})
    tracks = [
        track(status="candidate"),
        track("late", standing=LATE),
        track("dear", standing=DEAR),
        track("gone", "withdrawn", cheap),
        track("silent", "dropped", cheap),
        track("new", standing=None),
    ]
    assert best_offer(tracks, request_).supplier_id == "nordic"
    assert best_offer(tracks[1:], request_) is None


def test_better_offer_beats_a_candidate(request_):
    cheap = FAIR.model_copy(update={"unit_price": 80_000})
    tracks = [track(status="candidate"), track("atlas", standing=cheap)]
    assert best_offer(tracks, request_).supplier_id == "atlas"


@pytest.mark.parametrize(
    ("standings", "words"),
    [([None, None], "answered"), ([LATE], "20 days"), ([DEAR], "budget"), ([LATE, DEAR], "both")],
)
def test_no_deal_reason_names_the_obstacle(request_, standings, words):
    tracks = [track(f"s{i}", "dropped", t) for i, t in enumerate(standings)]
    assert words in no_deal_reason(tracks, request_)
