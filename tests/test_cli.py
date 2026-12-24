import re
import sqlite3
import sys

import pytest
from typer.testing import CliRunner

from negotiation_desk import runs, web
from negotiation_desk.agents.intake import IntakeDraft
from negotiation_desk.agents.llm_agent import AdviceList, InformedDraft
from negotiation_desk.checks.inbound import InjectionVerdict
from negotiation_desk.cli import app
from negotiation_desk.llm.errors import ModelSetupError, ModelUnavailable
from tests.fakes import FakeLlm

OFFLINE = [
    "run",
    "--offline",
    "--item",
    "laptops",
    "--quantity",
    "200",
    "--budget",
    "200.000 €",
    "--days",
    "21",
]


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DESK_MODEL", raising=False)
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:1")
    monkeypatch.delenv("DESK_FALLBACK_MODEL", raising=False)
    return tmp_path


def desk(*args, code=0):
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.output


def run_id(output) -> str:
    return re.search(r"run-[0-9a-f]+", output).group()


def orders(workdir) -> int:
    with sqlite3.connect(workdir / ".desk" / "suppliers.sqlite") as db:
        return db.execute("SELECT count(*) FROM orders").fetchone()[0]


def test_offline_run_then_approve_prints_one_order(workdir):
    output = desk(*OFFLINE)
    assert "Round 1" in output
    assert "desk approve" in output
    assert orders(workdir) == 0
    approved = desk("approve", run_id(output))
    assert "PO-" in approved
    assert orders(workdir) == 1


def test_second_approve_exits_1_and_keeps_one_order(workdir):
    run = run_id(desk(*OFFLINE))
    desk("approve", run)
    assert "already finished" in desk("approve", run, code=1)
    assert "already finished" in desk("reject", run, "--reason", "x", code=1)
    assert "already finished" in desk("resume", run, code=1)
    assert orders(workdir) == 1


@pytest.mark.parametrize(
    "command", [["approve"], ["resume"], ["show"], ["reject", "--reason", "x"], ["answer", "x"]]
)
def test_unknown_run_exits_1_with_a_message(command, workdir):
    name, *rest = command
    assert "No run called run-nope" in desk(name, "run-nope", *rest, code=1)
    assert not (workdir / ".desk").exists(), "looking up a run must not create files"


def test_reject_reopens_the_negotiation(workdir):
    run = run_id(desk(*OFFLINE))
    assert "desk approve" in desk("reject", run, "--reason", "Too expensive")
    assert orders(workdir) == 0


def test_answer_to_a_run_that_asked_nothing_is_refused():
    run = run_id(desk(*OFFLINE))
    assert "not waiting for an answer" in desk("answer", run, "hello", code=1)


def test_resume_of_a_waiting_run_shows_the_proposal_again():
    run = run_id(desk(*OFFLINE))
    assert "desk approve" in desk("resume", run)
    assert "desk approve" in desk("show", run)


def test_offline_needs_the_request_as_options():
    assert "--quantity" in desk("run", "--offline", "200 laptops", code=1)


def test_run_without_any_request_explains_itself():
    assert "desk run" in desk("run", code=1)


INTAKE = IntakeDraft(
    item="laptops", quantity=200, budget_text="240.000 €", latest_delivery_days=21, emphasis=[]
)
QUESTION = InformedDraft(
    kind="ask", message="Is your payment time flexible?", terms=None, claims=[], sources=[]
)


def use(monkeypatch, llm):
    monkeypatch.setattr(runs, "create_llm", lambda settings: llm)


def answers(**changes):
    base = {
        "intake": INTAKE,
        "negotiator": QUESTION,
        "strategist": AdviceList(advice=[]),
        "injection": InjectionVerdict(suspicious=False, reason=""),
    }
    return FakeLlm(**(base | changes))


def test_model_outage_saves_the_run_and_resume_finishes_it(monkeypatch):
    use(monkeypatch, answers(negotiator=ModelUnavailable("usage limit reached")))
    output = desk("run", "200 laptops ...", code=2)
    run = run_id(output)
    assert f"Run saved. Continue with: desk resume {run}" in output
    assert "usage limit reached" in output
    assert "stopped" in desk("approve", run, code=1)

    healthy = answers()
    use(monkeypatch, healthy)
    assert "desk approve" in desk("resume", run)
    assert healthy.texts("intake") == [], "finished steps are not paid for twice"


def test_missing_login_names_the_fix_and_saves_the_run(monkeypatch):
    use(monkeypatch, answers(intake=ModelSetupError("Open `claude` once and log in.")))
    output = desk("run", "200 laptops ...", code=2)
    assert "log in" in output
    assert "desk resume" in output


def test_question_is_shown_and_answered(monkeypatch):
    unclear = INTAKE.model_copy(update={"latest_delivery_days": None})
    use(monkeypatch, answers(intake=[unclear, INTAKE]))
    output = desk("run", "200 laptops ...")
    assert "deadline" in output
    assert "desk answer" in output
    assert "waiting for an answer" in desk("approve", run_id(output), code=1)
    assert "desk approve" in desk("answer", run_id(output), "three weeks")


def test_unusable_model_name_fails_before_a_run_is_created(workdir):
    assert "Unknown model" in desk("run", "200 laptops", "--model", "gemini:x", code=1)
    assert not (workdir / ".desk").exists()


def test_the_strategist_only_runs_when_asked_for(monkeypatch):
    plain = answers()
    use(monkeypatch, plain)
    desk("run", "200 laptops ...")
    assert plain.texts("strategist") == []

    coached = answers()
    use(monkeypatch, coached)
    run = run_id(desk("run", "200 laptops ...", "--strategist"))
    planned = len(coached.texts("strategist"))
    assert planned > 0
    desk("reject", run, "--reason", "Warranty is too short")
    assert len(coached.texts("strategist")) > planned, "the run keeps its settings"


def test_the_reason_for_a_rejection_reaches_the_negotiators(monkeypatch):
    llm = answers()
    use(monkeypatch, llm)
    run = run_id(desk("run", "200 laptops ..."))
    before = len(llm.texts("negotiator"))
    desk("reject", run, "--reason", "Warranty is too short, 240.000 EUR is all we have")
    later = [texts[-1] for texts in llm.texts("negotiator")[before:]]
    assert later
    assert all("Warranty is too short" in text for text in later)
    assert not any("240" in text for text in later)


def test_resume_with_another_model_keeps_it(monkeypatch):
    used = []

    def create(llm):
        def make(settings):
            used.append(settings.model)
            return llm

        monkeypatch.setattr(runs, "create_llm", make)

    create(answers(negotiator=ModelUnavailable("usage limit reached")))
    run = run_id(desk("run", "200 laptops ...", code=2))
    create(answers())
    desk("resume", run, "--model", "ollama")
    desk("reject", run, "--reason", "Too expensive")
    assert used[-2:] == ["ollama", "ollama"]


def test_resume_forgets_a_model_that_cannot_start(monkeypatch):
    def create(settings):
        if settings.model.startswith("openai"):
            raise ModelSetupError("OPENAI_API_KEY is not set")
        return answers()

    monkeypatch.setattr(runs, "create_llm", create)
    run = run_id(desk("run", "200 laptops ..."))
    desk("resume", run, "--model", "openai:gpt-x", code=1)
    desk("reject", run, "--reason", "Too expensive")


def test_memory_starts_with_the_archive_and_grows_with_every_run():
    output = desk(*OFFLINE, "--memory")
    assert "ollama pull bge-m3" in output, "says that it searches by words"
    before = desk("notes", "corvus")
    assert before.count("corvus-0") == 4
    assert "our own talks" not in before
    run = run_id(output)
    desk("approve", run)
    after = desk("notes", "corvus")
    assert f"{run}-corvus-bargaining" in after
    assert after.count("corvus-0") == 4


@pytest.mark.parametrize(
    ("command", "used"),
    [
        (["run", "200 laptops ..."], True),
        (["run", "200 laptops ...", "--no-memory"], False),
        (OFFLINE, False),  # fixed rules do not read notes
        ([*OFFLINE, "--memory"], True),
    ],
)
def test_memory_is_on_whenever_a_model_negotiates(workdir, monkeypatch, command, used):
    monkeypatch.setattr(runs, "create_llm", lambda settings: answers())
    desk(*command)
    assert (workdir / ".desk" / "memory.sqlite").exists() == used


def test_notes_can_be_searched():
    desk(*OFFLINE, "--memory")
    lines = desk("notes", "corvus", "--ask", "How much is one more year of warranty?")
    assert "warranty" in lines.split("\n")[1]


def test_notes_about_an_unknown_supplier():
    assert "atlas, nordic, vertex, corvus" in desk("notes", "acme", code=1)


def test_notes_work_before_the_first_run():
    assert "corvus-01" in desk("notes", "corvus")


def test_retrieval_needs_ollama():
    output = desk("retrieval", code=1)
    assert "ollama pull bge-m3" in output


def test_web_opens_the_page_with_the_chosen_model(monkeypatch):
    served = []
    monkeypatch.setattr("negotiation_desk.web.server.serve", lambda *args: served.append(args))
    desk("web", "--model", "ollama", "--no-browser", "--port", "9000")
    assert served == [("ollama:qwen2.5:7b", 9000, False)]
    assert "Unknown model" in desk("web", "--model", "gemini:x", code=1)


def test_web_without_its_packages_says_what_to_install(monkeypatch):
    # An earlier test may have imported the module, and then the missing package would not show.
    monkeypatch.delattr(web, "server", raising=False)
    monkeypatch.delitem(sys.modules, "negotiation_desk.web.server", raising=False)
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    assert "uv sync --extra web" in desk("web", "--no-browser", code=1)
