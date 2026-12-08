"""Check a build after the agent: build.json, and for ok or no_f2p, the claim itself, using only
the files under /tests. Writes /logs/verifier/check.json {valid, holds, problems},
config.json when an ok holds, and reward.txt: 1 when the claim holds. Needs only the standard
library."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

OUT = Path("/output")
LOGS = Path("/logs/verifier")
TESTS = Path("/tests")
REPO = Path("/repo")
STATUSES = ("ok", "no_f2p", "unbuildable")
NOT_PACKAGES = {"tests", "test", "testing", "docs", "doc", "examples", "scripts", "benchmarks"}


def problems_with(build: object) -> list[str]:
    """What is wrong with build.json and the files it needs."""
    if not isinstance(build, dict):
        return ["build.json must be an object"]
    out = [f"{key} must be a string" for key in ("status", "reason", "test_cmd", "notes")
           if not isinstance(build.get(key), str)]
    if build.get("status") not in STATUSES:
        out.append(f"status must be one of {', '.join(STATUSES)}")
    if build.get("status") in ("ok", "no_f2p"):
        if not str(build.get("test_cmd", "")).strip():
            out.append("test_cmd is empty")
        if not (OUT / "install.sh").is_file():
            out.append("/output/install.sh is missing")
    return out


def install_problems() -> list[str]:
    """The project must be installed from /repo in editable mode, if it is a package, and no
    site-packages may hold another copy of its packages: the tests would import that instead."""
    found = subprocess.run(
        ["find", "/", "-xdev", "(", "-path", "/proc", "-o", "-path", "/sys", ")", "-prune", "-o",
         "-type", "d", "(", "-name", "site-packages", "-o", "-name", "dist-packages", ")",
         "-print"], capture_output=True, text=True).stdout.split()
    roots = [REPO, REPO / "src"]
    packages = {d.name for root in roots if root.is_dir() for d in root.iterdir()
                if (d / "__init__.py").is_file() and d.name not in NOT_PACKAGES}
    out = [f"another copy of the package is installed: {Path(sp) / pkg}" for sp in found
           for pkg in sorted(packages)
           if (Path(sp) / pkg).is_dir() and not (Path(sp) / pkg).is_symlink()]
    package = (REPO / "setup.py").is_file() or any(
        (REPO / name).is_file()
        and any(t in (REPO / name).read_text(errors="replace") for t in tables)
        for name, tables in (("setup.cfg", ("[metadata]",)),
                             ("pyproject.toml", ("[build-system]", "[project]"))))
    if package and not any(str(REPO) in f.read_text(errors="replace") for sp in found
                           for pattern in ("*.pth", "*.egg-link", "__editable__*.py")
                           for f in Path(sp).glob(pattern) if f.is_file()):
        out.append("the project is not installed from /repo in editable mode")
    return out


def main() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    config = LOGS / "config.json"
    try:
        build = json.loads((OUT / "build.json").read_text())
        problems = problems_with(build)
    except (OSError, ValueError) as e:
        build, problems = {}, [f"build.json: {e}"]
    valid, holds = not problems, False
    if valid and build["status"] in ("ok", "no_f2p"):
        run = subprocess.run(["python3", str(TESTS / "validate.py"), build["test_cmd"], "--task",
                              str(TESTS / "task"), "--out", str(config), "--logs",
                              str(LOGS / "validate")], capture_output=True, text=True)
        try:
            summary = json.loads(run.stdout)
        except ValueError:
            summary = {"env_ok": False, "fail_to_pass": []}
            problems.append(f"validate failed: {run.stderr[-500:]}")
        if not summary["env_ok"]:
            problems.append("no test passes with the fix: the environment does not work")
        problems += install_problems()
        if build["status"] == "ok" and not summary["fail_to_pass"]:
            problems.append("no FAIL_TO_PASS test")
        if build["status"] == "no_f2p" and summary["fail_to_pass"]:
            problems.append(f"FAIL_TO_PASS is not empty: {summary['fail_to_pass'][:5]}")
        holds = not problems
    if not (valid and build["status"] == "ok" and holds):
        config.unlink(missing_ok=True)
    (LOGS / "check.json").write_text(json.dumps({"valid": valid, "holds": holds,
                                                 "problems": problems}, indent=1) + "\n")
    (LOGS / "reward.txt").write_text(f"{int(holds)}\n")


if __name__ == "__main__":
    main()
