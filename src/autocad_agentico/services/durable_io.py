"""Durable atomic JSON publication shared by transaction services."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4


def json_write(path: Path, data: dict) -> None:
    temporary = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
