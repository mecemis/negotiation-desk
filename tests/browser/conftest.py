"""The real page in a real browser. Run with: uv run pytest -m browser"""

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

import negotiation_desk.web

STATIC = Path(negotiation_desk.web.__file__).parent / "static"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FileServer(ThreadingHTTPServer):
    request_queue_size = 64  # the page asks for all its files at once


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve(command, cwd, url):
    env = os.environ | {"OLLAMA_HOST": "http://127.0.0.1:1"}
    process = subprocess.Popen(command, cwd=cwd, env=env)
    for _ in range(100):
        try:
            httpx.get(url)
            return process
        except httpx.TransportError:
            time.sleep(0.1)
    process.kill()
    raise RuntimeError(f"{url} did not start")


def is_problem(message) -> bool:
    """A refusal is a normal answer, but the browser logs it as an error."""
    return message.type == "error" and "409 (Conflict)" not in message.text


@pytest.fixture(scope="session")
def chromium():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(chromium):
    """Fails the test when the page logs an error or breaks its own content policy."""
    context = chromium.new_context(viewport={"width": 1400, "height": 1000})
    page, errors = context.new_page(), []
    page.set_default_timeout(5_000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if is_problem(m) else None)
    yield page
    context.close()
    assert errors == []


@pytest.fixture
def desk(tmp_path):
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    command = [sys.executable, "-m", "negotiation_desk.cli", "web", "--no-browser", "--port", str(port)]
    process = serve(command, tmp_path, url)
    yield url
    process.terminate()
    process.wait(10)


@pytest.fixture
def static_site(tmp_path):
    """The page as GitHub Pages serves it: files only, under a folder."""
    shutil.copytree(STATIC, tmp_path / "negotiation-desk")
    server = FileServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield tmp_path / "negotiation-desk", f"http://127.0.0.1:{server.server_port}/negotiation-desk/"
    server.shutdown()
