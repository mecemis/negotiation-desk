import json
import signal
import socket
import subprocess
import sys
import time

import httpx
import pytest

from negotiation_desk import runs
from negotiation_desk.web.desk import WebDesk
from negotiation_desk.web.server import create_app, serve

FORM = {"offline": True, "item": "laptops", "quantity": 200, "budget": "200,000 EUR", "days": 21}
HERE = "http://127.0.0.1:8808"


@pytest.fixture
async def desk():
    desk = WebDesk("ollama:qwen2.5:7b")
    yield desk
    await desk.close()


@pytest.fixture
async def client(desk):
    transport = httpx.ASGITransport(create_app(desk, port=8808))
    async with httpx.AsyncClient(transport=transport, base_url=HERE) as client:
        yield client


async def start(client, desk):
    response = await client.post("/api/runs", json=FORM)
    assert response.status_code == 201, response.text
    await desk.idle()
    return response.json()["run_id"]


async def test_the_whole_way_from_the_form_to_the_order(client, desk):
    run_id = await start(client, desk)
    assert desk.log(run_id).events[-1]["type"] == "proposal"
    assert (await client.get("/api/runs")).json()[0]["run_id"] == run_id
    answer = await client.post(f"/api/runs/{run_id}/decision", json={"approved": True})
    assert answer.status_code == 202
    await desk.idle()
    assert desk.log(run_id).events[-1]["outcome"] == "ordered"


async def test_a_reader_gets_the_events_it_has_not_seen(client, desk):
    run_id = await start(client, desk)
    await client.post(f"/api/runs/{run_id}/decision", json={"approved": True})
    await desk.idle()
    known = len(desk.log(run_id).events) - 2
    response = await client.get(f"/api/runs/{run_id}/events", headers={"Last-Event-ID": str(known)})
    assert response.headers["content-type"].startswith("text/event-stream")
    data = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    assert [e["seq"] for e in data] == [known + 1, known + 2]
    assert data[-1]["type"] == "finished", "the stream ends with the run, or this test would hang"


async def test_what_makes_no_sense_is_refused_with_a_reason(client, desk):
    run_id = await start(client, desk)
    refused = await client.post(f"/api/runs/{run_id}/continue")
    assert refused.status_code == 409
    assert "waiting for you" in refused.json()["detail"]
    empty = await client.post("/api/runs", json={"text": ""})
    assert empty.status_code == 409
    assert "Say what you need" in empty.json()["detail"]
    assert (await client.post(f"/api/runs/{run_id}/decision", json={"approved": False})).status_code == 422


@pytest.mark.parametrize("path", ["/api/runs/run-000000/events", "/api/runs/..%2f..%2fx/events"])
async def test_unknown_runs_are_not_found(client, path):
    assert (await client.get(path)).status_code == 404


async def test_another_site_cannot_start_or_approve(client):
    for origin in ("https://evil.example", "null", "http://127.0.0.1:9999"):
        response = await client.post("/api/runs", json=FORM, headers={"Origin": origin})
        assert response.status_code == 403
    assert (await client.post("/api/runs", json=FORM, headers={"Origin": HERE})).status_code == 201


async def test_another_name_for_this_computer_is_refused(client):
    for host in ("evil.example", "evil.example:8808", "127.0.0.1.evil.example:8808"):
        assert (await client.get("/api/runs", headers={"Host": host})).status_code == 403
    assert (await client.get("/api/runs", headers={"Host": "localhost:8808"})).status_code == 200


async def test_the_page_is_live_and_runs_only_our_own_files(client):
    page = await client.get("/")
    assert page.status_code == 200
    assert '<meta name="desk-mode" content="live">' in page.text
    policy = page.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "unsafe" not in policy
    assert "frame-ancestors 'none'" in policy
    assert page.headers["x-content-type-options"] == "nosniff"
    script = await client.get("/js/app.js")
    assert "javascript" in script.headers["content-type"]


async def test_the_page_learns_which_model_negotiates(client):
    assert (await client.get("/api/info")).json() == {"model": "ollama:qwen2.5:7b"}


async def test_the_standard_port_is_left_out_of_the_address(desk):
    transport = httpx.ASGITransport(create_app(desk, port=80))
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        assert (await client.get("/api/info")).status_code == 200


def test_a_port_in_use_is_reported_before_anything_opens(capsys, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        with pytest.raises(runs.Refused, match="--port"):
            serve("ollama", port, open_browser=True)
    assert "is open" not in capsys.readouterr().out
    assert opened == []


def test_ctrl_c_with_an_open_page_ends_quietly(workdir):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    command = [sys.executable, "-m", "negotiation_desk.cli", "web", "--no-browser", "--port", str(port)]
    process = subprocess.Popen(command, cwd=workdir, stderr=subprocess.PIPE, text=True)
    url = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=url, transport=httpx.HTTPTransport(retries=8), timeout=10) as client:
        run_id = client.post("/api/runs", json=FORM).json()["run_id"]
        with client.stream("GET", f"/api/runs/{run_id}/events") as stream:
            assert any('"proposal"' in line for line in stream.iter_lines())
            stopped = time.monotonic()
            process.send_signal(signal.SIGINT)
            errors = process.communicate(timeout=10)[1]
    assert time.monotonic() - stopped < 5
    assert "Traceback" not in errors
    assert "ERROR" not in errors
