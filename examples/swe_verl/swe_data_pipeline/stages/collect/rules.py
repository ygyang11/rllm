"""The rules a PR must meet to become a candidate, checked in order; the first it fails is its
reason."""

from __future__ import annotations

import re
from typing import Any

from swe_data_pipeline.languages.base import Language
from swe_data_pipeline.params import Collect, Range
from swe_data_pipeline.repo.github import MAX_FILES, Repo

_COMMENT = re.compile(r"<!--.*?-->", re.S)
_LINK = re.compile(r"https?://\S+")


def issue_text(issue: dict[str, Any]) -> str:
    """The issue's title and body without HTML comments, links masked: the instruction."""
    body = _LINK.sub("<link>", _COMMENT.sub("", issue["body"] or "")).strip()
    return f"{issue['title'].strip()}\n\n{body}"


def check(pr: dict[str, Any], repo: Repo, params: Collect,
          language: Language) -> tuple[str | None, dict[str, int]]:
    """The first rule the PR fails, or None, and its sizes {code_files, code_lines, test_files,
    test_lines}, counting the language's source files only."""
    code, test, runnable = [], [], 0
    for f in pr["files"]:
        if not f["path"].endswith(language.sources):
            continue
        if language.tests.search(f["path"]):
            test.append(f)
            runnable += bool(language.runnable.search(f["path"]))
        else:
            code.append(f)
    sizes = {"code_files": len(code), "code_lines": _lines(code),
             "test_files": len(test), "test_lines": _lines(test)}
    issues = pr["issues"]
    if pr["base_ref"] != repo.default_branch:
        return "branch", sizes
    if pr["issue_total"] != 1 or not issues or issues[0]["state"] != "CLOSED":
        return "issue", sizes
    if not code or not runnable:
        return "code_test", sizes
    if (pr["files_total"] > MAX_FILES      # the sizes need the whole file list
            or not _within(sizes["code_files"], params.files.code)
            or not _within(sizes["code_lines"], params.lines.code)
            or not _within(sizes["test_files"], params.files.test)
            or not _within(sizes["test_lines"], params.lines.test)):
        return "size", sizes
    if not _within(len(issue_text(issues[0])), params.issue_chars):
        return "issue_chars", sizes
    return None, sizes


def _lines(files: list[dict[str, Any]]) -> int:
    return sum(f["additions"] + f["deletions"] for f in files)


def _within(value: int, bounds: Range) -> bool:
    low, high = bounds
    return (low is None or value >= low) and (high is None or value <= high)
