"""collect: repositories and their merged PRs from GitHub, through the rules, into drafts."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

from swe_data_pipeline import languages
from swe_data_pipeline.harbor_task.task import draft, parse_id, task_id
from swe_data_pipeline.languages.base import Language
from swe_data_pipeline.params import Collect
from swe_data_pipeline.repo import git, github
from swe_data_pipeline.repo.github import Repo
from swe_data_pipeline.run.stage import RESULTS, Stage
from swe_data_pipeline.stages.collect.excluded import EXCLUDED
from swe_data_pipeline.stages.collect.rules import check, issue_text
from swe_data_pipeline.utils.files import read_jsonl
from swe_data_pipeline.utils.progress import Progress

_WORKERS = 8                           # repositories scanned at once


def run(stage: Stage) -> None:
    """Scan the repositories (params.repos or the search, less the excluded, in the order of a
    hash of their names), recording a result for each; stop once the candidates reach limit.
    With --tasks, only those PRs."""
    params: Collect = stage.params                          # type: ignore[assignment]
    language = languages.get(params.language)
    if stage.only:
        wanted: defaultdict[str, list[int]] = defaultdict(list)
        for task in stage.only:
            repo, number = parse_id(task)
            wanted[repo].append(number)
        progress = Progress("collect", len(wanted))
        for name, numbers in wanted.items():
            repo = github.repo(name)
            prs = [github.pull(repo, number) for number in numbers]
            given = _record(stage, repo, len(prs), prs, language, params, set(), _Room(None))
            progress.done(f"{repo.name}: {len(prs)} PRs -> {given} candidates")
        return
    done_rows = read_jsonl(stage.dir / RESULTS)
    done = {row["repo"] for row in done_rows}
    found = sum(pr["passed"] for row in done_rows for pr in row["prs"])
    if params.repos:
        repos = [github.repo(name) for name in params.repos]
    else:
        print("collect: searching repositories", flush=True)
        repos = github.search_repos(params)
    repos = sorted((r for r in repos if r.name not in EXCLUDED and r.name not in done),
                   key=lambda r: hashlib.sha1(r.name.encode()).hexdigest())
    print(f"collect: {len(repos)} repositories to scan", flush=True)
    room = _Room(None if params.limit is None else params.limit - found)
    scan = partial(_scan, stage, language=language, params=params, seen=_seen(stage), room=room,
                   progress=Progress("collect", len(repos)))
    with ThreadPoolExecutor(_WORKERS) as pool:
        for start in range(0, len(repos), _WORKERS):
            if room.left is not None and room.left <= 0:
                print("collect: the candidate limit is reached", flush=True)
                break
            list(pool.map(scan, repos[start:start + _WORKERS]))


class _Room:
    """How many more candidates limit allows, shared by the repositories scanned at once."""

    def __init__(self, left: int | None) -> None:
        self.left = left
        self._lock = threading.Lock()

    def take(self, wanted: int) -> int:
        """Up to wanted of the room; a negative number gives that much back."""
        with self._lock:
            if self.left is None:
                return wanted
            given = min(wanted, max(self.left, 0)) if wanted > 0 else wanted
            self.left -= given
            return given


def _scan(stage: Stage, repo: Repo, language: Language, params: Collect,
          seen: set[tuple[str, int]], room: _Room, progress: Progress) -> None:
    total, prs = github.merged_prs(repo, params.pr_merged)
    given = _record(stage, repo, total, prs, language, params, seen, room)
    progress.done(f"{repo.name}: {total} merged PRs -> {given} candidates")


def _record(stage: Stage, repo: Repo, merged: int, prs: list[dict[str, Any]], language: Language,
            params: Collect, seen: set[tuple[str, int]], room: _Room) -> int:
    """Check the repository's PRs, write the drafts of the newest candidates (per_repo at most,
    and what room allows), and record its result. Returns how many candidates it gave."""
    rows: list[dict[str, Any]] = []
    candidates: list[tuple[dict[str, Any], dict[str, int]]] = []
    for pr in sorted(prs, key=lambda p: p["merged_at"] or "", reverse=True):
        if (repo.name, pr["number"]) in seen:
            continue
        reason, sizes = check(pr, repo, params, language)
        if reason:
            rows.append({"number": pr["number"], "task": task_id(repo.name, pr["number"]),
                         "passed": False, "reason": reason})
        else:
            candidates.append((pr, sizes))
    kept = candidates[:params.per_repo]
    capped = len(candidates) - len(kept)
    kept = kept[:room.take(len(kept))]
    if kept:
        repo_dir = git.clone(repo.name)
        drafts = [_draft(stage, repo, repo_dir, pr, sizes, language, params.language)
                  for pr, sizes in kept]
        room.take(-sum(not row["passed"] for row in drafts))
        rows += drafts
    stage.record({"repo": repo.name, "stars": repo.stars, "topics": list(repo.topics),
                  "merged": merged, "capped": capped, "prs": rows})
    return sum(row["passed"] for row in rows)


def _draft(stage: Stage, repo: Repo, repo_dir: Path, pr: dict[str, Any], sizes: dict[str, int],
           language: Language, language_name: str) -> dict[str, Any]:
    task = task_id(repo.name, pr["number"])
    try:
        if not pr["merge_commit"]:
            raise ValueError("no merge commit")
        base, gold, test = git.patches(repo_dir, pr["merge_commit"], pr["commits"],
                                       [f["path"] for f in pr["files"]], language)
        if not gold.strip() or not test.strip():
            raise ValueError("an empty patch")
        version = git.version(repo_dir, base)
    except (subprocess.CalledProcessError, ValueError):
        return {"number": pr["number"], "task": task, "passed": False, "reason": "patch"}
    issue = pr["issues"][0]
    meta = {"repo": repo.name, "pr": pr["number"], "issue": issue["number"], "base": base,
            "version": version, "language": language_name, **sizes}
    with tempfile.TemporaryDirectory() as tmp:
        draft(Path(tmp) / task, language=language, instruction=issue_text(issue), gold=gold,
              test=test, metadata=meta)
        stage.save_task(task, Path(tmp) / task)
    return {"number": pr["number"], "task": task, "passed": True, "reason": None, **sizes,
            "version": version}


def _seen(stage: Stage) -> set[tuple[str, int]]:
    """The PRs of the other rounds' collect."""
    out: set[tuple[str, int]] = set()
    root = stage.data / "collect"
    for round_dir in root.iterdir() if root.is_dir() else ():
        if round_dir != stage.dir:
            for row in read_jsonl(round_dir / RESULTS):
                out.update((row["repo"], pr["number"]) for pr in row["prs"])
    return out
