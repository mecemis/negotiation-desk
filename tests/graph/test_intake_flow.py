from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from negotiation_desk.agents.intake import IntakeDraft
from negotiation_desk.agents.policy import NoStrategy
from negotiation_desk.agents.rule_bot import RuleBot
from negotiation_desk.graph.main import build_graph
from negotiation_desk.graph.state import Deps
from negotiation_desk.suppliers.simulator import SupplierSimulator
from negotiation_desk.suppliers.wording import TemplateWording
from tests.fakes import FakeLlm

CONFIG = {"configurable": {"thread_id": "r1"}}
FULL = IntakeDraft(
    item="laptops", quantity=200, budget_text="240.000 €", latest_delivery_days=21, emphasis=[]
)
NO_DEADLINE = FULL.model_copy(update={"latest_delivery_days": None})


def desk(tmp_path, profile, llm):
    gateway = SupplierSimulator(tmp_path / "s.sqlite", [profile], TemplateWording())
    deps = Deps(gateway=gateway, negotiator=RuleBot(), strategist=NoStrategy(), intake_llm=llm)
    return build_graph(deps, InMemorySaver())


async def test_missing_field_is_asked_and_the_answer_joins_the_text(tmp_path, profile):
    llm = FakeLlm(intake=[NO_DEADLINE, FULL])
    graph = desk(tmp_path, profile, llm)
    state = await graph.ainvoke({"run_id": "r1", "request_text": "200 laptops, 240.000 €"}, CONFIG)
    assert len(state["__interrupt__"][0].value["questions"]) == 1
    state = await graph.ainvoke(Command(resume="Within three weeks"), CONFIG)
    assert "offer" in state["__interrupt__"][0].value
    assert len(llm.calls) == 2, "asking must not repeat the first model call"
    second = llm.texts("intake")[1][0]
    assert "200 laptops, 240.000 €" in second
    assert "Within three weeks" in second


async def test_three_useless_answers_end_the_run(tmp_path, profile):
    graph = desk(tmp_path, profile, FakeLlm(intake=NO_DEADLINE))
    state = await graph.ainvoke({"run_id": "r1", "request_text": "200 laptops"}, CONFIG)
    for _ in range(3):
        assert "__interrupt__" in state
        state = await graph.ainvoke(Command(resume="soon"), CONFIG)
    assert state["outcome"] == "no_deal"
    assert "deadline" in state["reason"]
