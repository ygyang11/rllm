"""A stage of one round, <data>/<stage>/<round>/: results.jsonl, a result per task, and tasks/,
the tasks that passed. Stage code reads its input and writes its output only through Stage."""

from __future__ import annotations

import shutil
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from swe_data_pipeline.utils.files import append_jsonl, read_jsonl

STAGES = ("collect", "build", "judge", "review", "analysis")
CHAIN = ("collect", "build", "judge", "review", "rebuild", "analysis")   # rebuild writes to build/
RESULTS = "results.jsonl"
TASKS = "tasks"


def latest(stage_dir: Path) -> dict[str, dict[str, Any]]:
    """Each task's latest result, in the order tasks first appear; collect's results, one per
    repository, are opened into their PRs."""
    out: dict[str, dict[str, Any]] = {}
    for row in read_jsonl(stage_dir / RESULTS):
        for item in row["prs"] if "prs" in row else [row]:
            if item.get("task"):
                out[item["task"]] = item
    return out


def passed(stage_dir: Path) -> list[str]:
    return [task for task, row in latest(stage_dir).items() if row.get("passed")]


def settled(task_dir: Path) -> Path:
    """A task directory, put back first if saving it was cut short after it was moved aside."""
    old = task_dir.with_name(f".{task_dir.name}.old")
    if old.exists() and not task_dir.exists():
        old.rename(task_dir)
    return task_dir


@dataclass
class Stage:
    """One stage of one round: <data>/<name>/<run>/."""

    data: Path
    name: str
    run: str
    params: BaseModel                # this stage's section of the recorded parameters
    upstream: Path | None            # the nearest stage before it that is on; None for collect
    only: list[str] = field(default_factory=list)   # the tasks --tasks names; empty for all
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def dir(self) -> Path:
        return self.data / self.name / self.run

    def pending(self) -> list[str]:
        """The tasks to do: those upstream passed that have no result here, up to the stage's
        limit counting those done; with --tasks, those of them upstream passed."""
        if self.upstream is None:
            return list(self.only)
        ready = passed(self.upstream)
        if self.only:
            wanted = set(self.only)
            return [task for task in ready if task in wanted]
        done = latest(self.dir)
        todo = [task for task in ready if task not in done]
        limit = getattr(self.params, "limit", None)
        return todo if limit is None else todo[:max(limit - len(done), 0)]

    def source(self, task: str) -> Path:
        """The task's directory upstream."""
        if self.upstream is None:
            raise ValueError(f"{self.name} has no upstream")
        return settled(self.upstream / TASKS / task)

    def attempts(self, task: str) -> list[int]:
        """The numbers n of meta/<task>.<n>, in order."""
        prefix = f"{task}."
        return sorted(int(p.name[len(prefix):]) for p in (self.dir / "meta").glob(prefix + "*")
                      if p.name[len(prefix):].isdigit())

    def since(self, tasks: Iterable[str]) -> dict[str, int]:
        """For each task, the attempt this command starts after: the one its latest result
        concluded with, so that an attempt cut short since is resumed; with --tasks, its last
        one, so that a new attempt starts."""
        concluded = latest(self.dir)
        return {task: max(self.attempts(task), default=0) if self.only
                else concluded.get(task, {}).get("attempt", 0) for task in tasks}

    def task(self, task: str) -> Path:
        return settled(self.dir / TASKS / task)

    def save_task(self, task: str, src: Path, edits: Mapping[str, str] = {}) -> None:
        """Copy src to tasks/<task> with edits (relative path -> content) written over it: built
        in a temporary directory, then swapped into place."""
        dest = self.task(task)
        tmp, old = dest.with_name(f".{task}.tmp"), dest.with_name(f".{task}.old")
        for leftover in (tmp, old):
            shutil.rmtree(leftover, ignore_errors=True)
        shutil.copytree(src, tmp, symlinks=True)
        for rel, content in edits.items():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            (tmp / rel).write_text(content)
        if dest.exists():
            dest.rename(old)
        tmp.rename(dest)
        shutil.rmtree(old, ignore_errors=True)

    def record(self, row: dict[str, Any]) -> None:
        """Append the task's result. It marks the task done, so a passed task is saved before."""
        with self._lock:
            append_jsonl(self.dir / RESULTS, row)
