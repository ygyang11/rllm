"""build: each draft's environment, built by an agent in a meta-task, checked by its tests,
assembled into a final task, and gated by the oracle and nop on a fresh image.

Every attempt is a directory meta/<task>.<n> and its trials, so what an attempt came to is read
back from disk, and a run cut short goes on where it stopped."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from swe_data_pipeline import languages
from swe_data_pipeline.clients import bench
from swe_data_pipeline.harbor_task.task import TESTS, assemble, meta_task, metadata
from swe_data_pipeline.languages.base import Language
from swe_data_pipeline.repo import git
from swe_data_pipeline.run.stage import TASKS, Stage
from swe_data_pipeline.stages.build.schedule import Group, Reference, batch, group, references
from swe_data_pipeline.utils.files import read_json

TASK_DIR = Path(__file__).parent / "task"
ATTEMPTS = 2                           # the first and one retry
AGENT, ORACLE, NOP = "arktor", "oracle", "nop"
_RETRIED = {"no_result", "not_confirmed", "gate_failed"}
_ENDS = {"passed", "no_f2p", "unbuildable", "error"}
_LOG_TAIL = 200                        # lines of a gate's test output passed to the next attempt


def run(stage: Stage) -> None:
    _build(stage, stage.pending(), {})


def rebuild(stage: Stage, findings: Mapping[str, str]) -> None:
    """Build the tasks review sent back (task -> what review found) again from their drafts,
    with the old install.sh and the finding in previous/; their results carry rebuild: true."""
    _build(stage, list(findings), findings)


def _build(stage: Stage, tasks: list[str], findings: Mapping[str, str]) -> None:
    if not tasks:
        return
    refs = references(stage.data)
    groups = {task: group(stage.source(task)) for task in tasks}
    since = stage.since(tasks)
    failed: set[Group] = set()
    todo = list(tasks)

    def conclude(task: str, history: list[str]) -> None:
        n = since[task] + len(history)
        if history[-1] == "passed":
            stage.save_task(task, stage.dir / "gate" / f"{task}.{n}")
            refs.setdefault(groups[task],
                            Reference(stage.dir / TASKS / task, _notes(stage, task, n)))
        else:
            failed.add(groups[task])
        stage.record(_row(stage, task, since[task], n, history, rebuilt=task in findings))
        todo.remove(task)

    while True:
        for task in list(todo):
            history = _history(stage, task, since[task])
            if history and (history[-1] not in _RETRIED or len(history) >= ATTEMPTS):
                conclude(task, history)
        if not todo:
            return
        retrying = {task for task in todo if _history(stage, task, since[task])}
        now = batch(todo, groups, refs, retrying, failed)
        attempts = {task: _attempt(stage, task, since[task], refs.get(groups[task]),
                                   findings.get(task)) for task in now}
        bench.run([_meta(stage, task, n) for task, n in attempts.items()], [AGENT],
                  _work(stage, "agent"))
        gates = [_gate(stage, task, n) for task, n in attempts.items()
                 if _outcome(stage, task, n) == "gate"]
        bench.run(gates, [ORACLE, NOP], _work(stage, "gate"))
        for task, n in attempts.items():
            history = _history(stage, task, since[task])
            if len(history) < n - since[task]:          # Bench gave attempt n no result
                conclude(task, [*history, "error"])


def _attempt(stage: Stage, task: str, since: int, ref: Reference | None,
             finding: str | None) -> int:
    """The attempt to run now: the last one if it was cut short, else a new one, prepared."""
    numbers = stage.attempts(task)
    last = max([n for n in numbers if n > since], default=None)
    if last is not None and _outcome(stage, task, last) in ("pending", "gate"):
        return last
    n = max([since, *numbers]) + 1
    _prepare(stage, task, n, ref, last, finding)
    return n


def _prepare(stage: Stage, task: str, n: int, ref: Reference | None, last: int | None,
             finding: str | None) -> None:
    """Write meta/<task>.<n>: the meta-task, its materials, and the copies its tests use."""
    src = stage.source(task)
    language = languages.get(metadata(src)["language"])
    with meta_task(src, TASK_DIR, _meta(stage, task, n)) as (meta, materials):
        task_tests = materials / "task" / "tests"
        for name in ("test.sh", "grade.py"):
            shutil.copy2(TESTS / name, task_tests / name)
        files = _test_files((src / "tests" / "test.patch").read_text(), language)
        (task_tests / "test_files.txt").write_text("".join(f + "\n" for f in files))
        shutil.copy2(TASK_DIR / "tests" / "validate.py", materials / "validate.py")
        if ref is not None:
            _reference(materials / "reference", ref, src, language)
        if last is not None or finding is not None:
            _previous(stage, task, last, finding, materials / "previous")
        shutil.copytree(materials / "task", meta / "tests" / "task")


def _reference(dest: Path, ref: Reference, src: Path, language: Language) -> None:
    dest.mkdir()
    shutil.copy2(ref.task / "environment" / "install.sh", dest / "install.sh")
    config = json.loads((ref.task / "tests" / "config.json").read_text())
    (dest / "test_cmd.txt").write_text(config["test_cmd"] + "\n")
    (dest / "notes.md").write_text(ref.notes + "\n")
    theirs, ours = metadata(ref.task), metadata(src)
    try:
        diff = git.dependency_diff(git.clone(ours["repo"]), theirs["base"], ours["base"], language)
    except subprocess.CalledProcessError:
        diff = ""
    (dest / "dependencies.diff").write_text(diff)


def _previous(stage: Stage, task: str, last: int | None, finding: str | None, dest: Path) -> None:
    """What the next attempt learns from: the last attempt's delivery, why it was not accepted,
    and for a rebuild the old install.sh and what review found."""
    dest.mkdir()
    if last is not None:
        agent = bench.trial(_work(stage, "agent"), AGENT, f"{task}.{last}")
        if agent is not None:
            for path in (agent.output("install.sh"), agent.output("build.json"),
                         agent.dir / "verifier" / "check.json"):
                if path.is_file():
                    shutil.copy2(path, dest / path.name)
        for harness in (ORACLE, NOP):
            gate = bench.trial(_work(stage, "gate"), harness, f"{task}.{last}")
            if gate is not None:
                log = gate.dir / "verifier" / "test_output.txt"
                text = gate.error or (log.read_text(errors="replace") if log.is_file() else "")
                (dest / f"gate_{harness}.txt").write_text(
                    f"reward: {gate.reward}\n" + "\n".join(text.splitlines()[-_LOG_TAIL:]) + "\n")
    elif (stage.dir / TASKS / task / "environment" / "install.sh").is_file():
        shutil.copy2(stage.dir / TASKS / task / "environment" / "install.sh", dest / "install.sh")
    if finding is not None:
        (dest / "findings.md").write_text(finding + "\n")


def _gate(stage: Stage, task: str, n: int) -> Path:
    """gate/<task>.<n>: the final task assembled from the attempt, once."""
    gate = stage.dir / "gate" / f"{task}.{n}"
    if gate.exists():
        return gate
    agent = bench.trial(_work(stage, "agent"), AGENT, f"{task}.{n}")
    if agent is None:
        raise RuntimeError(f"{task}.{n}: no trial to assemble")
    src = stage.source(task)
    tmp = gate.with_name(f".{gate.name}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    gate.parent.mkdir(parents=True, exist_ok=True)
    assemble(src, language=languages.get(metadata(src)["language"]),
             install=agent.output("install.sh"),
             config=json.loads((agent.dir / "verifier" / "config.json").read_text()), dest=tmp)
    tmp.rename(gate)
    return gate


def _outcome(stage: Stage, task: str, n: int) -> str:
    """What attempt n came to: one of _RETRIED or _ENDS, or "pending" (no trial yet) or "gate"
    (accepted, not gated yet)."""
    agent = bench.trial(_work(stage, "agent"), AGENT, f"{task}.{n}")
    if agent is None:
        return "pending"
    if agent.failed:
        return "error"
    check = read_json(agent.dir / "verifier" / "check.json")
    build = read_json(agent.output("build.json"))
    if not isinstance(check, dict) or not check.get("valid") or not isinstance(build, dict):
        return "no_result"
    if build.get("status") == "unbuildable":
        return "unbuildable"
    if not check.get("holds"):
        return "not_confirmed"
    if build.get("status") == "no_f2p":
        return "no_f2p"
    if (not agent.output("install.sh").is_file()
            or not (agent.dir / "verifier" / "config.json").is_file()):
        return "no_result"
    oracle = bench.trial(_work(stage, "gate"), ORACLE, f"{task}.{n}")
    nop = bench.trial(_work(stage, "gate"), NOP, f"{task}.{n}")
    if oracle is None or nop is None:
        return "gate"
    if oracle.failed or nop.failed:      # an image install.sh fails to build is retried
        built = all(not (t.error or "").startswith("image_build_failed") for t in (oracle, nop))
        return "error" if built else "gate_failed"
    return "passed" if oracle.reward == 1 and nop.reward == 0 else "gate_failed"


def _history(stage: Stage, task: str, since: int) -> list[str]:
    """The outcomes of the attempts after since that have finished."""
    out = []
    n = since + 1
    while _meta(stage, task, n).is_dir():
        outcome = _outcome(stage, task, n)
        if outcome in ("pending", "gate"):
            break
        out.append(outcome)
        n += 1
    return out


def _row(stage: Stage, task: str, since: int, n: int, history: list[str],
         rebuilt: bool) -> dict[str, Any]:
    outcome = history[-1]
    reason = None if outcome == "passed" else outcome if outcome in _ENDS else "exhausted"
    row: dict[str, Any] = {"task": task, "passed": outcome == "passed", "reason": reason,
                           "attempt": n, "attempts": history}
    numbers = range(since + 1, n + 1)
    trials = [bench.trial(_work(stage, "agent"), AGENT, f"{task}.{k}") for k in numbers]
    trials += [bench.trial(_work(stage, "gate"), h, f"{task}.{k}")
               for k in numbers for h in (ORACLE, NOP)]
    found = [t for t in trials if t is not None]
    row["time"] = round(sum(t.seconds for t in found))
    row["tokens"] = {key: sum(t.tokens[key] for t in found)
                     for key in ("input", "cached", "output")}
    if outcome in ("unbuildable", "no_f2p"):
        agent = bench.trial(_work(stage, "agent"), AGENT, f"{task}.{n}")
        build = read_json(agent.output("build.json")) if agent is not None else None
        row["detail"] = str(build.get("reason", "")) if isinstance(build, dict) else ""
    if outcome == "passed":
        gate = stage.dir / "gate" / f"{task}.{n}"
        config = json.loads((gate / "tests" / "config.json").read_text())
        row.update(f2p=len(config["FAIL_TO_PASS"]), p2p=len(config["PASS_TO_PASS"]),
                   notes=_notes(stage, task, n))
    if rebuilt:
        row["rebuild"] = True
    return row


def _notes(stage: Stage, task: str, n: int) -> str:
    agent = bench.trial(_work(stage, "agent"), AGENT, f"{task}.{n}")
    build = read_json(agent.output("build.json")) if agent is not None else None
    return str(build.get("notes", "")) if isinstance(build, dict) else ""


def _test_files(patch: str, language: Language) -> list[str]:
    """The runnable test files test.patch leaves in place."""
    files, current = [], None
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            current = line.split(" b/", 1)[-1]
        elif line.startswith("+++ ") and current is not None:
            if line != "+++ /dev/null" and language.runnable.search(current):
                files.append(current)
            current = None
    return files


def _meta(stage: Stage, task: str, n: int) -> Path:
    return stage.dir / "meta" / f"{task}.{n}"


def _work(stage: Stage, name: str) -> Path:
    return stage.dir / "work" / name
