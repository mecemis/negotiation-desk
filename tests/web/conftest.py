import pytest

from negotiation_desk import runs
from negotiation_desk.agents.intake import IntakeDraft

DRAFT = IntakeDraft(
    item="laptops", quantity=200, budget_text="200,000 EUR", latest_delivery_days=21, emphasis=[]
)


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    return tmp_path


@pytest.fixture
def use(monkeypatch):
    def patch(llm):
        monkeypatch.setattr(runs, "create_llm", lambda settings: llm)
        return llm

    return patch
