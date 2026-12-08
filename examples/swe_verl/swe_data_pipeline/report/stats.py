"""What the stages did, from their results: printed as each stage ends, and by the stats command
across rounds."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from swe_data_pipeline.harbor_task.task import parse_id
from swe_data_pipeline.run.stage import CHAIN, RESULTS, STAGES, latest
from swe_data_pipeline.utils.files import read_jsonl


def summary(name: str, dirs: Sequence[Path]) -> str:
    """One stage over the given round directories: what came in, what passed (and from how many
    repositories), what was dropped and why, the stage's own counts, and time and tokens. For
    rebuild, dirs are build's and only rebuilt tasks count."""
    if name == "collect":
        return _collect([row for d in dirs for row in read_jsonl(d / RESULTS)])
    rows = [row for d in dirs for row in latest(d).values()]
    if name == "rebuild":
        rows = [row for row in rows if row.get("rebuild")]
    passed = [row for row in rows if row.get("passed")]
    repos = _repos(row["task"] for row in passed)
    parts = [f"{name}: {len(rows)} -> {len(passed)} passed ({repos} repos)",
             _counts("out", (row["reason"] for row in rows if not row.get("passed")))]
    if name in ("build", "rebuild"):
        parts.append(_counts("attempts", (a for row in rows for a in row.get("attempts", []))))
    elif name == "judge":
        parts.append(_counts("scores", (str(row["score"]) for row in rows if "score" in row)))
    elif name == "analysis":
        parts.append(_counts("difficulty",
                             (row["difficulty"] for row in rows if "difficulty" in row)))
        parts.append(_counts("types", (t for row in rows for t in row.get("types", []))))
    parts.append(_cost(rows))
    return "\n  ".join(part for part in parts if part)


def stats(data: Path, *, stages: Sequence[str] = (), runs: Sequence[str] = ()) -> str:
    """Each chosen stage over the chosen rounds (all by default), then the funnel."""
    chosen = list(stages) or list(CHAIN)
    rounds = list(runs) or sorted({d.name for s in STAGES if (data / s).is_dir()
                                   for d in (data / s).iterdir() if d.is_dir()})
    out = []
    for name in chosen:
        dirs = [data / ("build" if name == "rebuild" else name) / r for r in rounds]
        dirs = [d for d in dirs if d.is_dir()]
        if dirs:
            out.append(summary(name, dirs))
    funnel = []
    for name in STAGES:
        tasks = [t for r in rounds for t, row in latest(data / name / r).items()
                 if row.get("passed")]
        if tasks:
            funnel.append(f"{name} {len(tasks)} ({_repos(tasks)} repos)")
    out.append("funnel: " + " -> ".join(funnel))
    return "\n".join(out)


def _collect(rows: list[dict[str, Any]]) -> str:
    prs = [pr for row in rows for pr in row["prs"]]
    passed = [pr for pr in prs if pr["passed"]]
    given = {row["repo"] for row in rows if any(pr["passed"] for pr in row["prs"])}
    return "\n  ".join(part for part in (
        f"collect: {len(rows)} repos, {sum(row['merged'] for row in rows)} merged PRs -> "
        f"{len(passed)} candidates ({len(given)} repos)",
        _counts("out", (pr["reason"] for pr in prs if not pr["passed"])),
        f"capped by per_repo: {sum(row['capped'] for row in rows)}") if part)


def _counts(label: str, values: Iterable[str]) -> str:
    counts = Counter(values)
    return f"{label}: " + ", ".join(f"{k} {v}" for k, v in counts.most_common()) if counts else ""


def _repos(tasks: Iterable[str]) -> int:
    return len({parse_id(task)[0] for task in tasks})


def _cost(rows: list[dict[str, Any]]) -> str:
    seconds = sum(row.get("time", 0) for row in rows)
    tokens = Counter()
    for row in rows:
        tokens.update(row.get("tokens") or {})
    if not seconds and not tokens:
        return ""
    cached = f", {tokens['cached'] / tokens['input']:.0%} cached" if tokens["input"] else ""
    return (f"cost: {seconds / 3600:.1f} container-hours, "
            f"{(tokens['input'] + tokens['output']) / 1e6:.2f}M tokens{cached}")
