"""analysis: an agent labels each task with the types of change it needs, its difficulty, and
answers to the extra requirements. Every task is analyzed; those meeting long_horizon go on."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from swe_data_pipeline.clients import bench
from swe_data_pipeline.harbor_task.task import meta_task, with_labels
from swe_data_pipeline.params import Analysis, LongHorizon
from swe_data_pipeline.run.stage import Stage
from swe_data_pipeline.stages.analysis.taxonomy import BUCKETS, taxonomy_json
from swe_data_pipeline.utils.files import read_json

TASK_DIR = Path(__file__).parent / "task"
AGENT = "arktor"


def run(stage: Stage) -> None:
    """Analyze the pending tasks in one Bench run."""
    params: Analysis = stage.params                         # type: ignore[assignment]
    work = stage.dir / "work"
    tasks = stage.pending()
    since = stage.since(tasks)
    attempts = {task: _attempt(stage, task, since[task], params) for task in tasks}
    bench.run([stage.dir / "meta" / f"{task}.{n}" for task, n in attempts.items()], [AGENT], work)
    for task, n in attempts.items():
        trial = bench.trial(work, AGENT, f"{task}.{n}")
        row: dict[str, Any] = {"task": task, "attempt": n}
        analysis = read_json(trial.output("analysis.json")) if trial is not None else None
        if trial is None or trial.failed:
            row.update(passed=False, reason="error")
        elif trial.reward != 1 or analysis is None:
            row.update(passed=False, reason="no_result")
        else:
            labels = {"types": [t["type"] for t in analysis["types"]],
                      "difficulty": analysis["difficulty"]["bucket"],
                      "extras": [a["name"] for a in analysis["extras"] if a["answer"] == "yes"]}
            reason = _short(labels, params.long_horizon)
            row.update(passed=reason is None, reason=reason, types=labels["types"],
                       difficulty=labels["difficulty"],
                       extras={a["name"]: a["answer"] for a in analysis["extras"]})
            if reason is None:
                src = stage.source(task)
                stage.save_task(task, src, {"task.toml": with_labels(src, labels)})
        if trial is not None:
            row.update(time=round(trial.seconds), tokens=trial.tokens)
        stage.record(row)


def _short(labels: dict[str, Any], rule: LongHorizon | None) -> str | None:
    """Where the task falls short of long_horizon, or None if it meets it or there is none."""
    if rule is None:
        return None
    low, high = rule.difficulty
    rank = BUCKETS.index(labels["difficulty"])
    if ((low is not None and rank < BUCKETS.index(low))
            or (high is not None and rank > BUCKETS.index(high))):
        return "difficulty"
    count, (fewest, most) = len(labels["types"]), rule.types
    if (fewest is not None and count < fewest) or (most is not None and count > most):
        return "types"
    return None


def _attempt(stage: Stage, task: str, since: int, params: Analysis) -> int:
    """The attempt to run: the last one if this stage has not concluded it (Bench resumes it or
    already has its trial), else a new one, prepared; a task analyzed before gets its last
    analysis to keep."""
    last = max(stage.attempts(task), default=0)
    if last > since:
        return last
    n = last + 1
    previous = bench.trial(stage.dir / "work", AGENT, f"{task}.{last}") if last else None
    dest = stage.dir / "meta" / f"{task}.{n}"
    with meta_task(stage.source(task), TASK_DIR, dest) as (meta, materials):
        shutil.copy2(TASK_DIR / "tests" / "check.py", materials / "check.py")
        for where in (materials, meta / "tests"):
            (where / "taxonomy.json").write_text(taxonomy_json())
            if params.extra_requirements:
                extras = [e.model_dump() for e in params.extra_requirements]
                (where / "extras.json").write_text(json.dumps(extras, indent=1) + "\n")
        if previous is not None and previous.output("analysis.json").is_file():
            (materials / "previous").mkdir()
            shutil.copy2(previous.output("analysis.json"), materials / "previous" / "analysis.json")
    return n
