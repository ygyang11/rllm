"""Which tasks build together: tasks of one repository and version share a reference once one
of them is built, so a group without one sends a single task first."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from swe_data_pipeline.harbor_task.task import metadata
from swe_data_pipeline.run.stage import TASKS, latest

Group = tuple[str, str | None]         # (owner/name, x.y); None: no tag, the repository is a group


@dataclass(frozen=True)
class Reference:
    task: Path                         # a built task of the group
    notes: str                         # its build.json notes


def group(task: Path) -> Group:
    meta = metadata(task)
    return meta["repo"], meta.get("version")


def references(data: Path) -> dict[Group, Reference]:
    """A built task for each group, from every round's build."""
    refs: dict[Group, Reference] = {}
    root = data / "build"
    for round_dir in sorted(root.iterdir()) if root.is_dir() else ():
        for task, row in latest(round_dir).items():
            built = round_dir / TASKS / task
            if row.get("passed") and built.is_dir():
                refs.setdefault(group(built), Reference(built, row.get("notes") or ""))
    return refs


def batch(todo: Sequence[str], groups: Mapping[str, Group], refs: Mapping[Group, Reference],
          retrying: Collection[str], failed: Collection[Group]) -> list[str]:
    """The tasks to attempt now: those retrying, those whose group has a reference or lost a
    task, and one task of each group not started."""
    started = {groups[task] for task in retrying}
    out: list[str] = []
    for task in todo:
        g = groups[task]
        if task in retrying or g in refs or g in failed:
            out.append(task)
        elif g not in started:
            out.append(task)
            started.add(g)
    return out
