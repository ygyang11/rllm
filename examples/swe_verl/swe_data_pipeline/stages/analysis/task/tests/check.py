"""Check the form of an analysis against the taxonomy and the extra requirements. Usage:
check.py [ANALYSIS] [MATERIALS] (defaults /output/analysis.json and /tests). MATERIALS holds
taxonomy.json and, if there are extra requirements, extras.json. Prints each problem; exits 1 if
there is any. Needs only the standard library."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def problems_with(analysis: object, taxonomy: dict, extras: list[dict]) -> list[str]:
    if not isinstance(analysis, dict) or sorted(analysis) != ["difficulty", "extras", "types"]:
        return ["the analysis must be an object with exactly types, difficulty and extras"]
    out: list[str] = []
    types = analysis["types"]
    if not isinstance(types, list) or not types:
        out.append("types must list at least one type")
    else:
        names = [t.get("type") if isinstance(t, dict) else None for t in types]
        for i, t in enumerate(types):
            if not (isinstance(t, dict) and t.get("type") in taxonomy["types"]
                    and isinstance(t.get("reason"), str) and t["reason"].strip()):
                out.append(f"types[{i}] must have a type from taxonomy.json and a reason")
        if len(set(names)) != len(names):
            out.append("each type may be listed once")
    difficulty = analysis["difficulty"]
    if not (isinstance(difficulty, dict) and difficulty.get("bucket") in taxonomy["buckets"]
            and isinstance(difficulty.get("reason"), str) and difficulty["reason"].strip()):
        out.append(f"difficulty must have a bucket from {taxonomy['buckets']} and a reason")
    answers = analysis["extras"]
    wanted = [e["name"] for e in extras]
    if not isinstance(answers, list):
        out.append("extras must be a list")
    else:
        given = [a.get("name") for a in answers if isinstance(a, dict)]
        if sorted(given) != sorted(wanted):
            out.append(f"extras must answer exactly: {wanted}")
        for i, a in enumerate(answers):
            if not (isinstance(a, dict) and a.get("answer") in ("yes", "no")
                    and isinstance(a.get("reason"), str) and a["reason"].strip()):
                out.append(f"extras[{i}] must have answer yes or no and a reason")
    return out


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "/output/analysis.json")
    materials = Path(sys.argv[2] if len(sys.argv) > 2 else "/tests")
    taxonomy = json.loads((materials / "taxonomy.json").read_text())
    extras_file = materials / "extras.json"
    extras = json.loads(extras_file.read_text()) if extras_file.is_file() else []
    try:
        problems = problems_with(json.loads(path.read_text()), taxonomy, extras)
    except (OSError, ValueError) as e:
        problems = [f"{path}: {e}"]
    for problem in problems:
        print(problem)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
