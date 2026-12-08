"""runs.jsonl, a line per command run with its parameters and stage times, and .lock, which keeps
two commands off one data directory."""

from __future__ import annotations

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from swe_data_pipeline.run.stage import STAGES
from swe_data_pipeline.utils.files import read_jsonl, write_atomic

RUNS = "runs.jsonl"
LOCK = ".lock"


class Span(BaseModel):
    dir: str
    started: str
    ended: str | None = None
    model_config = {"extra": "forbid"}


class Line(BaseModel):
    run: str
    command: str
    args: dict[str, Any]
    params: dict[str, Any]
    started: str
    ended: str | None = None
    stages: dict[str, Span] = {}
    model_config = {"extra": "forbid"}


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


@contextmanager
def lock(data: Path) -> Iterator[None]:
    """Hold .lock for the command. Raises RuntimeError if another command holds it; the lock goes
    with the process, so a killed command leaves none behind. The data directory keeps itself out
    of git: the agents' trajectories in it can hold credentials."""
    data.mkdir(parents=True, exist_ok=True)
    if not (data / ".gitignore").exists():
        (data / ".gitignore").write_text("*\n")
    with (data / LOCK).open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise RuntimeError(f"another command is running on {data}") from e
        yield


def lines(data: Path) -> list[Line]:
    return [Line.model_validate(row) for row in read_jsonl(data / RUNS)]


def append(data: Path, line: Line) -> None:
    _write(data, [*lines(data), line])


def update(data: Path, line: Line) -> None:
    """Replace the line with the same run and start time."""
    _write(data, [line if (old.run, old.started) == (line.run, line.started) else old
                  for old in lines(data)])


def next_run(data: Path) -> str:
    """One more than the largest numbered round in any stage directory."""
    numbers = [int(d.name) for name in STAGES if (data / name).is_dir()
               for d in (data / name).iterdir() if d.is_dir() and d.name.isdigit()]
    return str(max(numbers, default=0) + 1)


def latest_run(data: Path) -> str | None:
    """The round of the last line."""
    found = lines(data)
    return found[-1].run if found else None


def _write(data: Path, found: list[Line]) -> None:
    write_atomic(data / RUNS, "".join(line.model_dump_json() + "\n" for line in found))
