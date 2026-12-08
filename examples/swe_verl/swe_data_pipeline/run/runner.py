"""Run one production command: settle the round and whether it starts or resumes, then run its
stages in order, printing what each did."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from swe_data_pipeline.params import Params, load
from swe_data_pipeline.report.stats import summary
from swe_data_pipeline.run import record
from swe_data_pipeline.run.record import Line, Span
from swe_data_pipeline.run.stage import CHAIN, RESULTS, STAGES, TASKS, Stage, latest
from swe_data_pipeline.stages.analysis import analysis
from swe_data_pipeline.stages.build import build
from swe_data_pipeline.stages.collect import collect
from swe_data_pipeline.stages.judge import judge
from swe_data_pipeline.stages.review import review
from swe_data_pipeline.utils.files import read_jsonl

STAGE_MODULES: dict[str, ModuleType] = {"collect": collect, "build": build, "judge": judge,
                                        "review": review, "analysis": analysis}


def execute(data: Path, command: str, *, run: str | None, tasks: list[str]) -> None:
    """Run command (run or a stage) on round run of data; by default a new round for collect and
    run, the latest for the others. Without --tasks, the first of its stages not finished in the
    round decides: the line that started it is resumed with the parameters it recorded, or a new
    line starts with the current params.yaml. With --tasks, a new line always starts, doing only
    those tasks."""
    with record.lock(data):
        n = run or (record.next_run(data) if command in ("collect", "run")
                    else record.latest_run(data))
        if n is None:
            raise ValueError(f"{data} has no round yet: run collect first")
        line, done = _line(data, n, command, tasks)
        if line is None:
            print(f"round {n} is complete" if command == "run" else f"{command}/{n} is done",
                  flush=True)
            return
        print(f"round {n}", flush=True)
        params = Params.model_validate(line.params)
        only = list(line.args.get("tasks") or [])
        for name in _plan(line.command, params):
            if name in done or (name in line.stages and line.stages[name].ended):
                continue
            stage_dir = "build" if name == "rebuild" else name
            upstream = None if name == "rebuild" else _upstream(data, n, name, params)
            (data / stage_dir / n).mkdir(parents=True, exist_ok=True)   # downstream needs it
            line.stages[name] = Span(dir=f"{stage_dir}/{n}", started=record.now())
            record.update(data, line)
            if name == "rebuild":
                _rebuild(data, n, params, only)
            else:
                STAGE_MODULES[name].run(Stage(data, name, n, getattr(params, name), upstream, only))
            print(summary(name, [data / stage_dir / n]), flush=True)
            line.stages[name].ended = record.now()
            record.update(data, line)
        line.ended = record.now()
        record.update(data, line)


def _line(data: Path, n: str, command: str, tasks: list[str]) -> tuple[Line | None, set[str]]:
    """The line this command runs under, and the stages already done in the round; no line when
    every stage it would run is done."""
    if tasks:
        return _new(data, n, command, tasks), set()
    mine = [line for line in record.lines(data) if line.run == n and not line.args.get("tasks")]
    done = {name for line in mine for name, span in line.stages.items() if span.ended}
    todo = [name for name in _plan(command, load(data / "params.yaml")) if name not in done]
    if not todo:
        return None, done
    started = [line for line in mine if todo[0] in line.stages]
    if started:
        line = started[-1]
        print(f"{todo[0]}/{n} was started by `{line.command}` at {line.started}: resuming it "
              "with the parameters recorded then; this command's options and params.yaml do "
              "not apply", flush=True)
        return line, done
    return _new(data, n, command, []), done


def _new(data: Path, n: str, command: str, tasks: list[str]) -> Line:
    params = load(data / "params.yaml")
    line = Line(run=n, command=command, args={"tasks": tasks},
                params=params.model_dump(mode="json"), started=record.now())
    record.append(data, line)
    return line


def _plan(command: str, params: Params) -> list[str]:
    """The stages command runs, in order, less those the parameters turn off."""
    if command == "run":
        return [name for name in CHAIN if params.enabled(name)]
    if command == "review":
        return ["review", "rebuild"]
    return [command]


def _upstream(data: Path, n: str, name: str, params: Params) -> Path | None:
    """The nearest stage before name that the parameters turn on; it must have run."""
    if name == "collect":
        return None
    before = [s for s in STAGES[:STAGES.index(name)] if params.enabled(s)]
    upstream = data / before[-1] / n
    if not upstream.is_dir():
        raise ValueError(f"{name}/{n} needs {before[-1]}/{n}, which has not run")
    return upstream


def _rebuild(data: Path, n: str, params: Params, only: list[str]) -> None:
    """Build again, once each, the tasks in whose environment review found a shortcut, then sync
    each one rebuilt, once, into judge and review with its final instruction."""
    build_dir, review_dir = data / "build" / n, data / "review" / n
    reviewed, built = latest(review_dir), latest(build_dir)
    findings = {task: row.get("detail") or "" for task, row in reviewed.items()
                if row.get("reason") == "shortcut_env" and not built.get(task, {}).get("rebuild")
                and (not only or task in only)}
    build.rebuild(Stage(data, "build", n, params.build, data / "collect" / n), findings)
    synced = {row["task"] for row in read_jsonl(review_dir / RESULTS) if row.get("rebuild")}
    judge_stage = Stage(data, "judge", n, params.judge, build_dir) if params.judge.enabled else None
    review_stage = Stage(data, "review", n, params.review,
                         judge_stage.dir if judge_stage else build_dir)
    for task, row in latest(build_dir).items():
        if (not (row.get("rebuild") and row.get("passed")) or task in synced
                or (only and task not in only)
                or latest(review_dir).get(task, {}).get("reason") != "shortcut_env"):
            continue
        src = build_dir / TASKS / task
        edits = {}
        if judge_stage is not None:
            edits = {"instruction.md": (judge_stage.task(task) / "instruction.md").read_text()}
            judge_stage.save_task(task, src, edits)
        review_stage.save_task(task, src, edits)
        review_stage.record({"task": task, "passed": True, "reason": None, "rebuild": True})
