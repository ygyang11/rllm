"""Local clones of the source repositories, kept outside the data directory: the patches of a
PR, the version of a commit, and the diff of dependency files between two commits."""

from __future__ import annotations

import re
import subprocess
import threading
from collections import defaultdict
from pathlib import Path

from swe_data_pipeline.languages.base import Language

CACHE = Path.home() / ".cache" / "swe_data_pipeline" / "repos"
_DIFF_LINES = 300                          # a dependency diff is cut to this many lines
_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def clone(repo: str) -> Path:
    """A blobless clone of owner/name in the cache, fetched again if it is there."""
    dest = CACHE / repo.replace("/", "__", 1)
    with _locks[repo]:
        if (dest / ".git").is_dir():
            _git(dest, "fetch", "--quiet", "--tags", "--force", "origin")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            _git(dest.parent, "clone", "--quiet", "--filter=blob:none", "--no-checkout",
                 f"https://github.com/{repo}.git", dest.name)
    return dest


def patches(repo_dir: Path, merge_commit: str, commits: int, files: list[str],
            language: Language) -> tuple[str, str, str]:
    """The base and the PR's diff, split by the language's test paths into (base, gold, test).
    The base is the merge commit's first parent, or for a PR rebased onto the branch, the commit
    before its first one: whichever gives a diff of exactly the PR's files. Raises ValueError if
    neither does."""
    for base in dict.fromkeys((f"{merge_commit}^1", f"{merge_commit}~{max(commits, 1)}")):
        changed = _git(repo_dir, "diff", "--name-only", "-z", "-M", base, merge_commit).split("\0")
        if sorted(f for f in changed if f) == sorted(files):
            break
    else:
        raise ValueError("no base gives the PR's files")
    base = _git(repo_dir, "rev-parse", base).strip()
    names = _git(repo_dir, "diff", "--name-only", "-z", "--no-renames", base,
                 merge_commit).split("\0")
    tests = [f for f in names if f and language.tests.search(f)]
    code = [f for f in names if f and not language.tests.search(f)]
    return (base, _diff(repo_dir, base, merge_commit, code),
            _diff(repo_dir, base, merge_commit, tests))


def version(repo_dir: Path, base: str) -> str | None:
    """The nearest tag before base as x.y, or None without one."""
    try:
        tag = _git(repo_dir, "describe", "--tags", "--abbrev=0", base).strip()
    except subprocess.CalledProcessError:
        return None
    match = re.search(r"(\d+)\.(\d+)", tag)
    return f"{match.group(1)}.{match.group(2)}" if match else None


def dependency_diff(repo_dir: Path, a: str, b: str, language: Language) -> str:
    """The diff of the language's dependency files from a to b, cut to 300 lines."""
    specs = [f":(glob){prefix}{pattern}" for pattern in language.dependencies
             for prefix in ("", "**/")]
    lines = _git(repo_dir, "diff", "--no-renames", a, b, "--", *specs).splitlines()
    if len(lines) > _DIFF_LINES:
        lines = lines[:_DIFF_LINES] + [f"... ({len(lines) - _DIFF_LINES} more lines)"]
    return "\n".join(lines) + ("\n" if lines else "")


def _diff(repo_dir: Path, a: str, b: str, files: list[str]) -> str:
    if not files:
        return ""
    return _git(repo_dir, "diff", "--binary", "--no-renames", a, b, "--", *files)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout
