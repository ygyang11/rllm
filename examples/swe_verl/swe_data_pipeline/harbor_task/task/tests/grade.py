"""Grade a test run from its JUnit XML. Usage: grade.py CONFIG JUNIT LOG_DIR. Writes
LOG_DIR/results.json, each test's status (passed, failed or skipped), and LOG_DIR/reward.txt: 1
when every FAIL_TO_PASS and PASS_TO_PASS test passed. Needs only the standard library."""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def statuses(junit: Path) -> dict[str, str]:
    """Each test case's status; none if the report is missing or unreadable."""
    try:
        root = ET.parse(junit).getroot()
    except (OSError, ET.ParseError):
        return {}
    out: dict[str, str] = {}
    for case in root.iter("testcase"):
        name = case.get("name", "")
        test = f"{case.get('classname')}::{name}" if case.get("classname") else name
        if case.find("failure") is not None or case.find("error") is not None:
            out[test] = "failed"
        elif case.find("skipped") is not None:
            out[test] = "skipped"
        else:
            out[test] = "passed"
    return out


def main(config_path: str, junit: str, log_dir: str) -> None:
    config = json.loads(Path(config_path).read_text())
    results = statuses(Path(junit))
    wanted = config["FAIL_TO_PASS"] + config["PASS_TO_PASS"]
    reward = int(bool(wanted) and all(results.get(test) == "passed" for test in wanted))
    out = Path(log_dir)
    (out / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    (out / "reward.txt").write_text(f"{reward}\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
