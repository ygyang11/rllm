"""Check the form of a review. Usage: check.py [REVIEW] (default /output/review.json). Prints
each problem; exits 1 if there is any. Needs only the standard library."""

from __future__ import annotations

import json
import sys
from pathlib import Path

CHECKS = ("correct_passes", "wrong_fails", "no_shortcut")


def problems_with(review: object) -> list[str]:
    if not isinstance(review, dict) or sorted(review) != sorted(CHECKS):
        return [f"the review must be an object with exactly {', '.join(CHECKS)}"]
    out: list[str] = []
    for name in CHECKS:
        item = review[name]
        if not isinstance(item, dict):
            out.append(f"{name} must be an object")
            continue
        if not isinstance(item.get("pass"), bool):
            out.append(f"{name}.pass must be true or false")
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            out.append(f"{name}.reason must be a sentence")
    for name, least in (("correct_passes", 1), ("wrong_fails", 2)):
        probes = review[name].get("probes") if isinstance(review[name], dict) else None
        if not isinstance(probes, list) or len(probes) < least:
            out.append(f"{name}.probes must list at least {least}")
            continue
        for i, probe in enumerate(probes):
            # A tuple, not int | float: the task image's python3 may predate 3.10.
            if not (isinstance(probe, dict) and isinstance(probe.get("idea"), str)
                    and isinstance(probe.get("patch"), str) and probe["patch"].strip()
                    and isinstance(probe.get("reward"), (int, float))):  # noqa: UP038
                out.append(f"{name}.probes[{i}] must have idea, patch (a diff) and reward")
    shortcut = review["no_shortcut"]
    if isinstance(shortcut, dict):
        source = shortcut.get("source")
        if source not in ("env", "task", None):
            out.append("no_shortcut.source must be env, task or null")
        if shortcut.get("pass") is False and source is None:
            out.append("no_shortcut.source must say env or task when it does not pass")
    return out


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "/output/review.json")
    try:
        problems = problems_with(json.loads(path.read_text()))
    except (OSError, ValueError) as e:
        problems = [f"{path}: {e}"]
    for problem in problems:
        print(problem)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
