from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.checks.outbound import CheckContext, check_outbound
from negotiation_desk.domain.models import Claim


async def draft(view, **changes):
    action, usage = await RuleBot().draft(view.model_copy(update=changes), [])
    assert usage == []
    return action


async def test_rule_bot_offers_target_on_supplier_terms(view):
    action = await draft(view)
    assert action.kind == "offer"
    assert action.terms == view.standing.model_copy(update={"unit_price": 80_000})


async def test_rule_bot_caps_delivery_at_the_deadline(view):
    late = view.standing.model_copy(update={"delivery_days": 40})
    action = await draft(view, standing=late, standing_ok=False)
    assert action.terms.delivery_days == 20


async def test_rule_bot_uses_a_cheaper_offer_as_pressure(view):
    assert (await draft(view)).claims == [Claim(field="unit_price", value=93_000)]
    assert (await draft(view, competing=[])).claims == []


async def test_rule_bot_accepts_at_target(view):
    assert (await draft(view, target_price=98_000)).kind == "propose_accept"


async def test_rule_bot_accepts_or_withdraws_at_the_end(view):
    assert (await draft(view, rounds_left=0)).kind == "propose_accept"
    assert (await draft(view, rounds_left=0, standing_ok=False)).kind == "withdraw"


async def test_rule_bot_messages_pass_the_post_check(view, request_):
    ctx = CheckContext(
        request=request_,
        supplier_standing=view.standing,
        competing=view.competing,
        supplier_names=["Atlas"],
        target_price=view.target_price,
        rounds_left=view.rounds_left,
    )
    assert check_outbound(await draft(view), ctx) == []
