"""The tasks of the chosen rounds, from each round's last stage that is on, copied into one
dataset directory."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path

from swe_data_pipeline.params import Params
from swe_data_pipeline.run import record
from swe_data_pipeline.run.stage import STAGES, TASKS, latest, settled


def export(data: Path, out: Path, *, runs: Sequence[str] = (), extra: str | None = None) -> int:
    """Copy the passed tasks into out, a new or empty directory, and return how many; a task in
    several rounds comes from the latest. A round counts by its whole-round lines, or by its
    --tasks lines if it has no other; one whose last stage has not finished is skipped with a
    notice. extra keeps the tasks analysis found meet it."""
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty")
    lines = record.lines(data)
    chosen: dict[str, Path] = {}
    rounds = set(runs) or {line.run for line in lines}
    for run in sorted(rounds, key=lambda r: int(r) if r.isdigit() else -1):
        mine = [line for line in lines if line.run == run]
        mine = [line for line in mine if not line.args.get("tasks")] or mine
        if not mine:
            print(f"round {run}: no record, skipped")
            continue
        final = last_stage(Params.model_validate(mine[-1].params))
        if not any(final in line.stages and line.stages[final].ended for line in mine):
            print(f"round {run}: {final} has not finished, skipped")
            continue
        if extra is not None and final != "analysis":
            raise ValueError(f"round {run} has no analysis to answer --extra {extra}")
        stage_dir = data / final / run
        for task, row in latest(stage_dir).items():
            if row.get("passed") and (extra is None or row.get("extras", {}).get(extra) == "yes"):
                chosen[task] = settled(stage_dir / TASKS / task)
    out.mkdir(parents=True, exist_ok=True)
    for task, src in chosen.items():
        shutil.copytree(src, out / task)
    return len(chosen)


def last_stage(params: Params) -> str:
    """The last stage the parameters turn on."""
    return [name for name in STAGES if params.enabled(name)][-1]
