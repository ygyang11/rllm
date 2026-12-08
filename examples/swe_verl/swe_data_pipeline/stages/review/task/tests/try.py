"""Try a patch against the task's tests: put /repo back to the base, apply the patch, run the
tests as they are graded, and print the reward and each FAIL_TO_PASS and PASS_TO_PASS test's
status. /repo is left at the base. Needs only the standard library.

Usage: try.py PATCH [--task DIR]    (DIR defaults to /materials/task)"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path("/repo")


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("patch", type=Path)
    parser.add_argument("--task", type=Path, default=Path("/materials/task"))
    args = parser.parse_args()
    tests = args.task / "tests"
    patch = args.patch.resolve()
    config = json.loads((tests / "config.json").read_text())
    restore([patch, tests / "test.patch"])
    applied = subprocess.run(["git", "apply", str(patch)], cwd=REPO, capture_output=True, text=True)
    if applied.returncode != 0:
        restore([patch, tests / "test.patch"])
        sys.exit(f"the patch does not apply:\n{applied.stderr}")
    with tempfile.TemporaryDirectory() as tmp:
        logs = Path(tmp)
        subprocess.run(["bash", str(tests / "test.sh")], env={**os.environ, "LOG_DIR": tmp})
        results = (json.loads((logs / "results.json").read_text())
                   if (logs / "results.json").is_file() else {})
        reward = int((logs / "reward.txt").read_text().strip() or 0)
    restore([patch, tests / "test.patch"])
    print(json.dumps({
        "reward": reward,
        "fail_to_pass": {t: results.get(t, "missing") for t in config["FAIL_TO_PASS"]},
        "pass_to_pass": {t: results.get(t, "missing") for t in config["PASS_TO_PASS"]},
    }, indent=1))


if __name__ == "__main__":
    main()
