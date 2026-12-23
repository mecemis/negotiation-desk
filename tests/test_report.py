from negotiation_desk.domain.models import Terms
from negotiation_desk.report import proposal_text, round_text

NORDIC = Terms(unit_price=95_500, delivery_days=15, warranty_months=36, payment_days=30)
LATE = Terms(unit_price=91_000, delivery_days=35, warranty_months=12, payment_days=30)
PLAIN = Terms(unit_price=94_000, delivery_days=20, warranty_months=12, payment_days=0)


def track(supplier_id, terms, status="active"):
    standing = terms.model_dump() if terms else None
    return {"supplier_id": supplier_id, "status": status, "standing": standing, "missed": 0, "history": []}


def state(request_, *tracks):
    return {"request": request_.model_dump(mode="json"), "tracks": list(tracks), "round": 4}


def test_round_lists_every_supplier(request_):
    text = round_text(4, [track("nordic", NORDIC, "candidate"), track("atlas", None)])
    assert "Round 4" in text
    assert "955 EUR" in text
    assert "36 months" in text
    assert "no answer" in text


def test_proposal_explains_why_cheaper_offers_lost(request_):
    data = state(request_, track("nordic", NORDIC), track("atlas", LATE), track("vertex", PLAIN))
    offer = {"supplier_id": "nordic", "round": 4, "terms": NORDIC.model_dump()}
    text = proposal_text("run-1", data, {"offer": offer, "alternatives": [], "reason": "settled"})
    assert "Atlas is cheaper but needs 35 days" in text
    assert "Vertex is cheaper but" in text
    assert "191,000 EUR" in text
    assert "desk approve run-1" in text
    assert "desk reject run-1" in text


def test_proposal_says_when_the_winner_is_the_cheapest(request_):
    offer = {"supplier_id": "vertex", "round": 4, "terms": PLAIN.model_dump()}
    data = state(request_, track("nordic", NORDIC), track("vertex", PLAIN))
    assert "cheapest" in proposal_text(
        "run-1", data, {"offer": offer, "alternatives": [], "reason": "rounds"}
    )
