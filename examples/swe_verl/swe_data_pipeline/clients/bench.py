"""Arktor-Bench, through its command line: run a set of tasks, and read each trial back from the
run directory. Only this module knows Bench's run directory format and statuses."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO, Any

import yaml

from swe_data_pipeline.clients.llm import Endpoint

CONFIG = "arktor-bench.yaml"
HOME = Path.home() / ".arktor-bench"
DATASET = "swe-data-pipeline"
_FAILED = {"env_error", "model_error"}     # Docker or the model service, after Bench's retries
_PHASES = ("environment", "setup", "agent", "collect", "verify")


class BenchError(RuntimeError):
    """Bench stopped the run, or is not set up."""


@dataclass(frozen=True)
class Trial:
    failed: bool                       # Docker or the model service failed it
    reward: float | None
    dir: Path                          # result.json, artifacts/, verifier/, agent/
    seconds: float                     # from building the environment to the end of verify
    tokens: dict[str, int]             # {input, cached, output} of the agent
    error: str | None                  # "<kind>: <message>" of the first phase that failed

    def output(self, name: str) -> Path:
        """A file the task delivered under /output."""
        return self.dir / "artifacts" / "output" / name


def run(tasks: Sequence[Path], harnesses: Sequence[str], out: Path) -> None:
    """Run each task once with each harness into out. The tasks become a dataset of links in a
    temporary directory (a --tasks list of tens of thousands would not fit in one argument), and
    the user's Bench config, with datasets replaced by it, runs there. Given the same tasks and
    out again, Bench keeps the trials already done. Bench's output goes to <out>.log and,
    indented, to the terminal. Raises BenchError if arktor-bench is not on PATH or stops."""
    if not tasks:
        return
    if shutil.which("arktor-bench") is None:
        raise BenchError("arktor-bench is not on PATH")
    config = _config()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="swe-data-pipeline-") as tmp:
        root = Path(tmp) / "dataset"
        root.mkdir()
        for task in tasks:
            (root / task.name).symlink_to(task.resolve())
        config["datasets"] = {DATASET: {"path": str(root)}}
        path = Path(tmp) / CONFIG
        path.write_text(yaml.safe_dump(config, sort_keys=False))
        os.chmod(path, 0o600)
        log = out.with_name(out.name + ".log")
        argv = ["arktor-bench", "run", DATASET, ",".join(harnesses), "--trials", "1",
                "--out", str(out.resolve())]
        with log.open("a") as f:
            f.write(f"\n# {datetime.now().isoformat(timespec='seconds')} {len(tasks)} tasks\n")
            f.flush()
            with subprocess.Popen(argv, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace") as proc:
                try:
                    _relay(proc.stdout, f)
                except KeyboardInterrupt:      # Bench got it too: let it stop its trials first
                    _relay(proc.stdout, f)
                    raise
            code = proc.returncode
    if code != 0:
        tail = log.read_text().splitlines()[-15:]
        raise BenchError(f"arktor-bench run exited {code}; see {log}:\n" + "\n".join(tail))


def trial(out: Path, harness: str, task: str) -> Trial | None:
    """The trial of task with harness in out, or None if it has no readable result."""
    trial_dir = out / "harness" / harness / task / "1"
    try:
        result = json.loads((trial_dir / "result.json").read_text())
    except (OSError, ValueError):
        return None
    metrics = (result.get("agent") or {}).get("metrics") or {}
    errors = [(result[name] or {}).get("error") for name in _PHASES if result.get(name)]
    error = next((f"{e['kind']}: {e['message']}" for e in errors if e), None)
    return Trial(failed=result.get("status") in _FAILED, reward=result.get("reward"),
                 dir=trial_dir, seconds=_seconds(result),
                 tokens={"input": metrics.get("total_prompt_tokens") or 0,
                         "cached": metrics.get("total_cached_tokens") or 0,
                         "output": metrics.get("total_completion_tokens") or 0},
                 error=error)


def judge_endpoint() -> Endpoint:
    """run.judge in the user's Bench config. Raises BenchError if it is not set."""
    judge = (_config().get("run") or {}).get("judge")
    if not judge or not judge.get("model") or not judge.get("base_url"):
        raise BenchError(f"judge needs run.judge (model, base_url, api_key) in {CONFIG}")
    return Endpoint(model=judge["model"], base_url=judge["base_url"],
                    api_key=judge.get("api_key") or "")


def _config() -> dict[str, Any]:
    """The user's Bench config, found where Bench looks: the working directory, then
    ~/.arktor-bench."""
    for path in (Path(CONFIG), HOME / CONFIG):
        if path.is_file():
            return yaml.safe_load(path.read_text()) or {}
    raise BenchError(f"no {CONFIG} in the working directory or {HOME}")


def _seconds(result: dict[str, Any]) -> float:
    phases = [result[name] for name in _PHASES if result.get(name)]
    if not phases:
        return 0.0
    start = datetime.fromisoformat(phases[0]["started_at"])
    end = datetime.fromisoformat(phases[-1]["finished_at"])
    return max((end - start).total_seconds(), 0.0)


def _relay(stream: IO[str] | None, log: IO[str]) -> None:
    """Copy each line of Bench's output to the log, and indented to the terminal, as it comes."""
    if stream is None:
        return
    for line in stream:
        log.write(line)
        log.flush()
        print("  " + line.rstrip("\n"), flush=True)
