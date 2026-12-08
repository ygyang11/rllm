"""Validate an environment for a task: run its tests once on the base and three times with the
reference fix, and find FAIL_TO_PASS and PASS_TO_PASS. Tests whose results differ across the
three runs are dropped as flaky. Needs only the standard library.

Usage: validate.py TEST_CMD [--task DIR] [--out FILE] [--logs DIR]
  TEST_CMD  runs the test files appended to it and writes JUnit XML to $JUNIT_XML
  --task    the task: tests/{test.sh, grade.py, test.patch, test_files.txt}, solution/gold.patch
  --out     where to write config.json
  --logs    where each run's output goes
Prints a JSON summary: env_ok (some test passed in all three runs with the fix), fail_to_pass,
pass_to_pass, flaky.
/repo is left at the base."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO = Path("/repo")
RUNS_WITH_FIX = 3


def restore(patches: list[Path]) -> None:
    """Put /repo's tracked files and index back to the base and remove the files the patches
    create."""
    subprocess.run(["git", "reset", "--quiet", "--hard"], cwd=REPO, check=True)
    for patch in patches:
        summary = subprocess.run(["git", "apply", "--summary", str(patch)], cwd=REPO,
                                 capture_output=True, text=True).stdout
        for line in summary.splitlines():
            if line.strip().startswith("create mode"):
                (REPO / line.split(maxsplit=3)[3]).unlink(missing_ok=True)


def run_tests(task: Path, test_cmd: str, files: list[str], logs: Path) -> dict[str, str]:
    """One run of the task's test.sh with a config of these tests; each test's status."""
    logs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        here = Path(tmp)
        for name in ("test.sh", "grade.py", "test.patch"):
            shutil.copy2(task / "tests" / name, here / name)
        config = {"test_cmd": test_cmd, "test_files": files, "FAIL_TO_PASS": [], "PASS_TO_PASS": []}
        (here / "config.json").write_text(json.dumps(config))
        try:
            subprocess.run(["bash", str(here / "test.sh")],
                           env={**os.environ, "LOG_DIR": str(logs)}, timeout=660)
        except subprocess.TimeoutExpired:
            return {}
    try:
        return json.loads((logs / "results.json").read_text())
    except (OSError, ValueError):
        return {}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("test_cmd")
    parser.add_argument("--task", type=Path, default=Path("/materials/task"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--logs", type=Path, default=Path("/tmp/validate"))
    args = parser.parse_args()
    task: Path = args.task
    gold, test = task / "solution" / "gold.patch", task / "tests" / "test.patch"
    files = (task / "tests" / "test_files.txt").read_text().split()

    restore([gold, test])
    before = run_tests(task, args.test_cmd, files, args.logs / "before")
    after, applied = [], True
    for i in range(1, RUNS_WITH_FIX + 1):
        restore([gold, test])
        applied = subprocess.run(["git", "apply", str(gold)], cwd=REPO).returncode == 0
        if not applied:
            after = [{}]
            break
        after.append(run_tests(task, args.test_cmd, files, args.logs / f"fix{i}"))
    restore([gold, test])

    names = set().union(*after)
    stable = {t for t in names if len({run.get(t) for run in after}) == 1}
    fail_to_pass = sorted(t for t in stable
                          if after[0][t] == "passed" and before.get(t) != "passed")
    pass_to_pass = sorted(t for t in stable
                          if after[0][t] == "passed" and before.get(t) == "passed")
    summary = {"env_ok": any(after[0][t] == "passed" for t in stable), "gold_applies": applied,
               "fail_to_pass": fail_to_pass, "pass_to_pass": pass_to_pass,
               "flaky": sorted(names - stable), "logs": str(args.logs)}
    print(json.dumps(summary, indent=1))
    if args.out:
        args.out.write_text(json.dumps({"test_cmd": args.test_cmd, "test_files": files,
                                        "FAIL_TO_PASS": fail_to_pass,
                                        "PASS_TO_PASS": pass_to_pass}, indent=1) + "\n")


if __name__ == "__main__":
    main()
