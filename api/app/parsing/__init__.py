"""Reads files that clients send. Every call runs in a separate, limited process.

The child gets no secrets, no database address and no storage keys. A file that crashes it, or
uses too much memory or time, fails that one document and nothing else.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parents[2]
#: Seconds of waiting. Two hundred scanned pages take most of this on a slow machine.
TIMEOUT = 1800


class ParseError(Exception):
    """The file cannot be used. ``code`` is stable and safe to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@contextmanager
def run(
    task: str, data: bytes | Path, timeout: float = TIMEOUT, **options: Any
) -> Iterator[Output]:
    """Run ``task`` on ``data``. The files it wrote exist until the ``with`` block ends.

    A path is moved into the working folder, so a large file is never held in memory.
    """
    with tempfile.TemporaryDirectory(prefix="swift-parse-") as folder:
        work = Path(folder)
        if isinstance(data, Path):
            shutil.move(data, work / "input")
        else:
            (work / "input").write_bytes(data)
        (work / "options.json").write_text(json.dumps(options), encoding="utf-8")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONPATH": str(ROOT),
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "C.UTF-8",
            "HOME": folder,
            "TMPDIR": folder,
            "OMP_THREAD_LIMIT": "1",
        }
        if tessdata := os.environ.get("TESSDATA_PREFIX"):
            env["TESSDATA_PREFIX"] = tessdata
        try:
            done = subprocess.run(  # noqa: S603
                [sys.executable, "-m", "app.parsing.child", task],
                cwd=work,
                env=env,
                timeout=timeout,
                capture_output=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ParseError("took_too_long") from None
        result = work / "result.json"
        if not result.exists():
            raise ParseError("unreadable" if done.returncode > 0 else "too_complex")
        reply = json.loads(result.read_text(encoding="utf-8"))
        if "error" in reply:
            raise ParseError(str(reply["error"]))
        yield Output(reply, work)


class Output:
    def __init__(self, reply: dict[str, Any], folder: Path) -> None:
        self.reply, self.folder = reply, folder

    def path(self, name: str) -> Path:
        return self.folder / Path(name).name

    def file(self, name: str) -> bytes:
        return self.path(name).read_bytes()
