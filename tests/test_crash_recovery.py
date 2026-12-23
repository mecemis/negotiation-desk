import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
RUN = ["run", "--offline", "--item", "laptops", "--quantity", "200", "--budget", "200.000 €", "--days", "21"]


def desk(folder, *args, crash_after=-1):
    env = os.environ | {
        "CRASH_AFTER": str(crash_after),
        "SENT_LOG": str(folder / "sent.log"),
        "PYTHONPATH": str(ROOT),
    }
    command = [sys.executable, "-m", "tests.crash_app", *args]
    return subprocess.run(
        command, cwd=folder, env=env, capture_output=True, text=True, timeout=60, check=False
    )


def rows(folder, query):
    with sqlite3.connect(folder / ".desk" / "suppliers.sqlite") as db:
        return db.execute(query).fetchall()


def without_run(text) -> str:
    return re.sub(r"run-[0-9a-f]+", "run", text)


def replies(folder):
    stored = rows(folder, "SELECT message_id, reply FROM replies")
    return {without_run(message_id): json.loads(reply) for message_id, reply in stored}


@pytest.mark.parametrize("crash_after", [1, 6])
def test_killed_process_resumes_without_duplicates(tmp_path, crash_after):
    calm, crashed = tmp_path / "calm", tmp_path / "crashed"
    calm.mkdir()
    crashed.mkdir()
    normal = desk(calm, *RUN)
    assert normal.returncode == 0, normal.stderr

    first = desk(crashed, *RUN, crash_after=crash_after)
    assert first.returncode == 9
    run = re.search(r"run-[0-9a-f]+", first.stdout).group()
    resumed = desk(crashed, "resume", run)
    assert resumed.returncode == 0, resumed.stderr

    assert replies(crashed) == replies(calm)
    steps = "SELECT supplier_id, state FROM states ORDER BY supplier_id"
    assert rows(crashed, steps) == rows(calm, steps)

    texts = defaultdict(list)
    for line in (crashed / "sent.log").read_text().splitlines():
        message_id, text = json.loads(line)
        texts[message_id].append(text)
    assert any(len(sent) > 1 for sent in texts.values()), "the crash must have forced a second send"
    assert all(len(set(sent)) == 1 for sent in texts.values()), "a resumed run sends the very same text"

    for _ in range(2):
        desk(crashed, "approve", run)
    assert rows(crashed, "SELECT count(*) FROM orders") == [(1,)]
