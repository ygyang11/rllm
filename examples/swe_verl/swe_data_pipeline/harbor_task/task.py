"""The Harbor tasks this pipeline makes: drafts from collect, final tasks from build, meta-tasks
that wrap a task for an agent stage, and the labels analysis adds."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import tomllib

from swe_data_pipeline.languages.base import Language

TEMPLATE = Path(__file__).parent / "task"
TESTS = TEMPLATE / "tests"                    # test.sh and grade.py: every final task's, unchanged
_TOML = (TEMPLATE / "task.toml").read_text()
_MATERIALS = "COPY materials /materials\nRUN mkdir -p /output\n"


def task_id(repo: str, number: int) -> str:
    """owner/name and a PR number as a task id, e.g. encode__httpx-3123."""
    return f"{repo.replace('/', '__', 1)}-{number}"


def parse_id(task: str) -> tuple[str, int]:
    """The repository and PR number a task id names."""
    repo, _, number = task.rpartition("-")
    return repo.replace("__", "/", 1), int(number)


def metadata(task: Path) -> dict[str, Any]:
    """The task's [metadata]."""
    return dict(tomllib.loads((task / "task.toml").read_text()).get("metadata", {}))


def draft(dest: Path, *, language: Language, instruction: str, gold: str, test: str,
          metadata: dict[str, Any]) -> None:
    """Write a draft: the instruction, both patches, the Dockerfile's base and repo layers for
    metadata's repo and base, and task.toml."""
    head, _ = language.layers()
    (dest / "environment").mkdir(parents=True)
    (dest / "solution").mkdir()
    (dest / "tests").mkdir()
    (dest / "instruction.md").write_text(instruction.rstrip() + "\n")
    (dest / "solution" / "gold.patch").write_text(gold)
    (dest / "tests" / "test.patch").write_text(test)
    dockerfile = head.replace("{repo}", metadata["repo"]).replace("{base}", metadata["base"])
    (dest / "environment" / "Dockerfile").write_text(dockerfile)
    (dest / "task.toml").write_text(_render(metadata))


def assemble(draft: Path, *, language: Language, install: Path, config: dict[str, Any],
             dest: Path) -> None:
    """A final task at dest: the draft with install.sh and the install layer, the fixed test and
    solution scripts, and config.json."""
    shutil.copytree(draft, dest)
    _, tail = language.layers()
    shutil.copy2(install, dest / "environment" / "install.sh")
    with (dest / "environment" / "Dockerfile").open("a") as f:
        f.write(tail)
    for name in ("test.sh", "grade.py"):
        shutil.copy2(TESTS / name, dest / "tests" / name)
    shutil.copy2(TEMPLATE / "solution" / "solve.sh", dest / "solution" / "solve.sh")
    (dest / "tests" / "config.json").write_text(json.dumps(config, indent=1) + "\n")


@contextmanager
def meta_task(task: Path, spec: Path, dest: Path) -> Iterator[tuple[Path, Path]]:
    """A meta-task at dest from spec (a stage's task/): the task's environment/ with
    COPY materials /materials added to its Dockerfile, and the whole task copied into
    materials/task/. Yields the meta-task, still in a temporary directory beside dest, and its
    materials directory, for the stage to add its own files; then moves it to dest."""
    tmp = dest.with_name(f".{dest.name}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(spec, tmp, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(task / "environment", tmp / "environment")
    with (tmp / "environment" / "Dockerfile").open("a") as f:
        f.write("\n" + _MATERIALS)
    materials = tmp / "environment" / "materials"
    shutil.copytree(task, materials / "task")
    yield tmp, materials
    tmp.rename(dest)


def with_labels(task: Path, labels: dict[str, Any]) -> str:
    """task.toml with labels added to its [metadata], for save_task's edits."""
    return _render({**metadata(task), **labels})


def _render(meta: dict[str, Any]) -> str:
    """task.toml for this metadata. Values are strings, numbers, booleans or lists of strings,
    which JSON writes as TOML does."""
    lines = [f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in meta.items()
             if value is not None]
    return _TOML.replace("{metadata}", "\n".join(lines))
