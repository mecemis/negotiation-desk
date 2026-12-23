"""Runs a local CLI safely: no shell, own process group, empty working directory."""

import asyncio
import os
import signal
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProcessResult:
    code: int
    stdout: str
    stderr: str


async def run_process(
    argv: list[str], stdin: str, cwd: Path, timeout_s: float, drop_env: tuple[str, ...] = ()
) -> ProcessResult:
    env = {k: v for k, v in os.environ.items() if k not in drop_env}
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
        env=env,
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(timeout_s):
            stdout, stderr = await process.communicate(stdin.encode())
    finally:
        if process.returncode is None:
            _kill_group(process.pid)
            await process.wait()
    return ProcessResult(
        process.returncode or 0, stdout.decode(errors="replace"), stderr.decode(errors="replace")
    )


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
