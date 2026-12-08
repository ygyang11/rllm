"""review: an agent probes each task in its own environment and reports three checks. A task
passes when all three do; a shortcut in the environment sends it back to build."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from swe_data_pipeline.clients import bench
from swe_data_pipeline.harbor_task.task import meta_task
from swe_data_pipeline.run.stage import Stage
from swe_data_pipeline.utils.files import read_json

TASK_DIR = Path(__file__).parent / "task"
AGENT = "arktor"
_TOOLS = ("try.py", "check.py")        # from the template's tests/ into the materials


def run(stage: Stage) -> None:
    """Review the pending tasks in one Bench run."""
    tasks = stage.pending()
    since = stage.since(tasks)
    attempts = {task: _attempt(stage, task, since[task]) for task in tasks}
    work = stage.dir / "work"
    bench.run([stage.dir / "meta" / f"{task}.{n}" for task, n in attempts.items()], [AGENT], work)
    for task, n in attempts.items():
        trial = bench.trial(work, AGENT, f"{task}.{n}")
        reason, detail = _verdict(trial)
        if reason is None:
            stage.save_task(task, stage.source(task))
        row: dict[str, Any] = {"task": task, "passed": reason is None, "reason": reason,
                               "detail": detail, "attempt": n}
        if trial is not None:
            row.update(time=round(trial.seconds), tokens=trial.tokens)
        stage.record(row)


def _verdict(trial: bench.Trial | None) -> tuple[str | None, str]:
    """The reason the task fails, or None, and what the review said about it."""
    if trial is None or trial.failed:
        return "error", ""
    review = read_json(trial.output("review.json"))
    if trial.reward != 1 or review is None:
        return "no_result", ""
    for name in ("correct_passes", "wrong_fails"):
        if not review[name]["pass"]:
            return name, review[name]["reason"]
    shortcut = review["no_shortcut"]
    if not shortcut["pass"]:
        return f"shortcut_{shortcut['source']}", shortcut["reason"]
    return None, ""


def _attempt(stage: Stage, task: str, since: int) -> int:
    """The attempt to run: the last one if this stage has not concluded it (Bench resumes it or
    already has its trial), else a new one, prepared."""
    last = max(stage.attempts(task), default=0)
    if last > since:
        return last
    n = last + 1
    meta = stage.dir / "meta" / f"{task}.{n}"
    with meta_task(stage.source(task), TASK_DIR, meta) as (_, materials):
        for name in _TOOLS:
            shutil.copy2(TASK_DIR / "tests" / name, materials / name)
    return n
