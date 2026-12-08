"""Files a reader never sees half of, JSON, and JSON lines."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def write_atomic(path: Path, text: str) -> None:
    """Write text to path through a temporary file next to it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def read_json(path: Path) -> Any:
    """The JSON in path, or None if it is missing or unreadable."""
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """The rows of a JSON lines file, or none if it is missing. A last line cut short by a crash
    is skipped; a bad line elsewhere raises ValueError."""
    if not path.is_file():
        return []
    lines = [line for line in path.read_bytes().split(b"\n") if line.strip()]
    rows: list[dict[str, Any]] = []
    for i, line in enumerate(lines):
        try:
            rows.append(json.loads(line))
        except ValueError as e:
            if i == len(lines) - 1:
                break
            raise ValueError(f"{path}:{i + 1}: {e}") from e
    return rows


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    """Append a row as one line, first dropping a last line a crash cut short."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        end = f.tell()
        if end:
            with path.open("rb") as r:
                r.seek(end - 1)
                if r.read(1) != b"\n":
                    f.truncate(path.read_bytes().rfind(b"\n") + 1)
        f.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
