import json
import sys

import pytest


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    """Puts a script on PATH that records how it was called and prints a canned answer."""

    def install(
        name: str,
        stdout: str = "",
        last_message: str | None = None,
        sleep: float = 0,
        code: int = 0,
        stderr: str = "",
    ):
        record = tmp_path / f"{name}.json"
        body = tmp_path / f"{name}_body.py"
        script = tmp_path / name
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{body}" "$@"\n')
        body.write_text(
            "import json, os, sys, time\n"
            "argv = sys.argv[1:]\n"
            f"json.dump({{'argv': argv, 'stdin': sys.stdin.read(), 'cwd': os.listdir('.'),"
            f" 'pid': os.getpid(), 'env': sorted(os.environ)}}, open({str(record)!r}, 'w'))\n"
            f"time.sleep({sleep})\n"
            f"last = {last_message!r}\n"
            "if last is not None: open(argv[argv.index('-o') + 1], 'w').write(last)\n"
            f"print({stdout!r})\n"
            f"print({stderr!r}, file=sys.stderr)\n"
            f"print({stderr!r}, file=sys.stderr)\n"
            f"sys.exit({code})\n"
        )
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        return lambda: json.loads(record.read_text())

    return install
