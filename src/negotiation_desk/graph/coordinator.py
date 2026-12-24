"""The coordinator's rules: who is still in, which offer is best, when to stop. No LLM here."""

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field

from negotiation_desk.agents.policy import Exchange, SupplierView
from negotiation_desk.domain.models import Frozen, Offer, Request, Terms
from negotiation_desk.domain.scoring import buyer_score, is_feasible, target_price
from negotiation_desk.domain.trades import trade_values
from negotiation_desk.graph.state import MAX_COST_USD, RoundResult
from negotiation_desk.knowledge.notes import Note

MAX_MODEL_CALLS = 80
MAX_MISSED_IN_A_ROW = 2
STALLED_ROUNDS = 2

TrackStatus = Literal["active", "candidate", "withdrawn", "dropped"]
StopReason = Literal["rounds", "settled", "no_progress", "cost", "no_suppliers"]
_IN_PLAY = ("active", "candidate")


class SupplierTrack(Frozen):
    supplier_id: str
    status: TrackStatus = "active"
    standing: Terms | None = None  # the best offer this supplier has made so far
    missed: int = 0
    history: list[Exchange] = Field(default_factory=list)


def apply_results(
    tracks: list[SupplierTrack], results: list[RoundResult], request: Request
) -> list[SupplierTrack]:
    by_supplier = {r["supplier_id"]: r for r in results}
    return [
        _apply(t, by_supplier[t.supplier_id], request) if t.supplier_id in by_supplier else t for t in tracks
    ]


def _apply(track: SupplierTrack, result: RoundResult, request: Request) -> SupplierTrack:
    if result["outcome"] == "missed":
        missed = track.missed + 1
        status = "dropped" if missed >= MAX_MISSED_IN_A_ROW else track.status
        return track.model_copy(update={"missed": missed, "status": status})

    statuses: dict[str, TrackStatus] = {
        "accepted": "candidate",
        "candidate": "candidate",
        "withdrawn": "withdrawn",
    }
    update: dict[str, Any] = {"missed": 0, "status": statuses.get(result["outcome"], track.status)}
    if result["terms"]:
        update["standing"] = _better(track.standing, Terms.model_validate(result["terms"]), request)
    if result["exchange"]:
        update["history"] = [*track.history, Exchange.model_validate(result["exchange"])]
    return track.model_copy(update=update)


def _better(old: Terms | None, new: Terms, request: Request) -> Terms:
    """Offers stay valid for the whole run, so a worse counter does not replace a good one."""
    if old is None or not is_feasible(old, request):
        return new
    if is_feasible(new, request) and buyer_score(new, request) >= buyer_score(old, request):
        return new
    return old


def ranked_offers(tracks: list[SupplierTrack], request: Request) -> list[Offer]:
    """Every acceptable offer that is still open, best first."""
    offers = [
        Offer(supplier_id=t.supplier_id, round=_offered_in(t), terms=t.standing)
        for t in tracks
        if t.status in _IN_PLAY and t.standing and is_feasible(t.standing, request)
    ]
    return sorted(offers, key=lambda o: buyer_score(o.terms, request), reverse=True)


def best_offer(tracks: list[SupplierTrack], request: Request) -> Offer | None:
    return next(iter(ranked_offers(tracks, request)), None)


def _offered_in(track: SupplierTrack) -> int:
    return next((e.round for e in track.history if e.terms == track.standing), 0)


def stop_reason(state: Mapping[str, Any], max_cost_usd: float = MAX_COST_USD) -> StopReason | None:
    statuses = {t["status"] for t in state["tracks"]}
    if not statuses & set(_IN_PLAY):
        return "no_suppliers"
    if "active" not in statuses:
        return "settled"
    usage = state.get("usage", [])
    if len(usage) >= MAX_MODEL_CALLS or sum(u["cost_usd"] for u in usage) >= max_cost_usd:
        return "cost"
    if state["round"] >= state["max_rounds"]:
        return "rounds"
    return "no_progress" if _stalled(state["best_scores"]) else None


def count_round(best_scores: list[float | None], score: float | None, asked: bool) -> list[float | None]:
    """A question pays off in a later round, so a round with one never counts as a round without progress."""
    improved = not best_scores or (score is not None and (best_scores[-1] is None or score > best_scores[-1]))
    return best_scores if asked and not improved else [*best_scores, score]


def _stalled(best_scores: list[float | None]) -> bool:
    """Without an acceptable offer there is nothing to protect yet, so we keep trying."""
    if len(best_scores) <= STALLED_ROUNDS:
        return False
    before, *recent = best_scores[-STALLED_ROUNDS - 1 :]
    return before is not None and all(score is None or score <= before for score in recent)


def build_views(
    tracks: list[SupplierTrack],
    request: Request,
    round_: int,
    max_rounds: int,
    strategies: dict[str, str],
    rejection: str | None = None,
    notes: Mapping[str, list[Any]] | None = None,
) -> dict[str, SupplierView]:
    """What each negotiator may see this round. Competing offers come without names."""
    best = best_offer(tracks, request)
    target = target_price(request, round_, best.terms.unit_price if best else None)
    worth = trade_values(request)
    return {
        t.supplier_id: SupplierView(
            brief=request.public_brief(),
            round=round_,
            rounds_left=max_rounds - round_,
            standing=t.standing,
            standing_ok=is_feasible(t.standing, request),
            competing=competing_terms(tracks, t.supplier_id),
            target_price=target,
            history=t.history,
            strategy=strategies.get(t.supplier_id),
            trade_values=worth,
            rejection=rejection,
            notes=[Note.model_validate(n) for n in (notes or {}).get(t.supplier_id, [])],
        )
        for t in tracks
        if t.status == "active" and t.standing
    }


def competing_terms(tracks: list[SupplierTrack], supplier_id: str) -> list[Terms]:
    return [
        t.standing for t in tracks if t.supplier_id != supplier_id and t.status in _IN_PLAY and t.standing
    ]


def no_deal_reason(tracks: list[SupplierTrack], request: Request) -> str:
    standings = [t.standing for t in tracks if t.standing]
    if not standings:
        return "No supplier answered."
    days = request.latest_delivery_days
    limit = f"{days} day{'' if days == 1 else 's'}"
    if any(is_feasible(t, request) for t in standings):
        return "The negotiations ended without an agreement."
    if all(t.delivery_days > days for t in standings):
        return f"No supplier could deliver within {limit}."
    if all(t.unit_price * request.quantity > request.budget_total for t in standings):
        return "No offer was within the budget."
    return f"No offer met both the budget and the deadline of {limit}."
