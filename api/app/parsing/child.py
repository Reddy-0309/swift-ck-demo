"""The limited process. Started by ``app.parsing.run``; it never sees a secret."""

from __future__ import annotations

import json
import resource
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

GB = 1024**3
LIMITS = {
    resource.RLIMIT_AS: 3 * GB,
    resource.RLIMIT_CPU: 1800,
    resource.RLIMIT_FSIZE: GB // 2,
    resource.RLIMIT_NOFILE: 256,
    resource.RLIMIT_CORE: 0,
}
#: Turning four hours of video into four sizes takes far longer than reading a document.
LONGER = {"video": {resource.RLIMIT_CPU: 12 * 3600, resource.RLIMIT_AS: 6 * GB}}


def main() -> int:
    task = sys.argv[1]
    for what, most in (LIMITS | LONGER.get(task, {})).items():
        hard = resource.getrlimit(what)[1]
        most = most if hard == resource.RLIM_INFINITY else min(most, hard)
        resource.setrlimit(what, (most, most))

    from app.parsing import ParseError, courseware, documents, slides, video

    options = json.loads(Path("options.json").read_text(encoding="utf-8"))
    tasks: dict[str, Callable[..., dict[str, Any]]] = {
        "read": documents.read,
        "pictures": documents.pictures,
        "slides": slides.build,
        "template": slides.check_template,
    }
    on_disk: dict[str, Callable[..., dict[str, Any]]] = {
        "package": lambda: courseware.unpack(Path("input")),
        "video": video.build,
    }
    reply: dict[str, object]
    try:
        if task in on_disk:
            reply = on_disk[task](**options)
        else:
            reply = tasks[task](Path("input").read_bytes(), **options)
    except ParseError as exc:
        reply = {"error": exc.code}
    except MemoryError:
        reply = {"error": "too_complex"}
    except Exception:  # a hostile file can raise anything; the parent needs one answer
        reply = {"error": "unreadable"}
    Path("result.json").write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
