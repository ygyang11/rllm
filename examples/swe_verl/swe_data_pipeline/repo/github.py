"""GitHub: search repositories and fetch merged pull requests with the issues they close and
their files. The token comes from GITHUB_TOKEN."""

from __future__ import annotations

import calendar
import os
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import requests

from swe_data_pipeline.params import Collect, Months

API = "https://api.github.com"
MAX_FILES = 100                          # files of a PR fetched at most
_SEARCH_LIMIT = 1000                     # results a search returns at most
_PR_FIELDS = ("number mergedAt baseRefName mergeCommit{oid} commits{totalCount} "
              "closingIssuesReferences(first:3){totalCount nodes{number state title body}} "
              f"files(first:{MAX_FILES})"
              "{totalCount nodes{path additions deletions}}")
_SEARCH_PRS = ("query($q:String!,$after:String){search(query:$q,type:ISSUE,first:50,after:$after)"
               "{issueCount pageInfo{hasNextPage endCursor} nodes{... on PullRequest{"
               + _PR_FIELDS + "}}}}")
_PULL = ("query($o:String!,$n:String!,$num:Int!){repository(owner:$o,name:$n)"
         "{pullRequest(number:$num){" + _PR_FIELDS + "}}}")


@dataclass(frozen=True)
class Repo:
    name: str                          # owner/name
    stars: int
    default_branch: str
    license: str
    topics: tuple[str, ...]            # for statistics only


class GitHubError(RuntimeError):
    """A request GitHub refused or kept failing."""


def search_repos(params: Collect) -> list[Repo]:
    """Repositories matching params, neither forks nor archived, each once. A query matching more
    than a search returns is split by star range."""
    found: dict[str, Repo] = {}
    for license_ in params.licenses:
        base = f"language:{params.language} license:{license_} fork:false archived:false"
        for qualifier, months in (("created", params.repo_created), ("pushed", params.repo_pushed)):
            if months != (None, None):
                base += f" {qualifier}:{_dates(months)}"
        low, high = params.stars
        for repo in _search_stars(base, low or 0, high):
            found.setdefault(repo.name, repo)
    return list(found.values())


def repo(name: str) -> Repo:
    """One repository."""
    return _repo(_rest(f"/repos/{name}"))


def merged_prs(repo: Repo, merged: Months) -> tuple[int, list[dict[str, Any]]]:
    """The repository's PRs merged in the window, and how many there are. A window holding more
    than a search returns is split in halves."""
    start = date.fromisoformat(f"{merged[0]}-01") if merged[0] else date(2008, 1, 1)
    end = _month_end(merged[1]) if merged[1] else date.today()
    return _merged(repo, start, end)


def pull(repo: Repo, number: int) -> dict[str, Any]:
    """One PR, in the same form as merged_prs gives."""
    owner, name = repo.name.split("/", 1)
    data = _graphql(_PULL, {"o": owner, "n": name, "num": number})
    node = (data.get("repository") or {}).get("pullRequest")
    if node is None:
        raise GitHubError(f"{repo.name}#{number}: no such pull request")
    return _pr(node)


def _search_stars(base: str, low: int, high: int | None) -> list[Repo]:
    stars = f"{low}..{high}" if high is not None else f">={low}"
    query = f"{base} stars:{stars}"
    first = _search(query, page=1)
    total = first["total_count"]
    if total > _SEARCH_LIMIT and (high is None or high > low):
        mid = low * 2 if high is None else (low + high) // 2
        mid = max(mid, low)
        return _search_stars(base, low, mid) + _search_stars(base, mid + 1, high)
    repos = [_repo(item) for item in first["items"]]
    for page in range(2, (min(total, _SEARCH_LIMIT) + 99) // 100 + 1):
        repos += [_repo(item) for item in _search(query, page=page)["items"]]
    return repos


def _search(query: str, *, page: int) -> dict[str, Any]:
    time.sleep(2.1)                      # the search API takes 30 requests a minute
    return _rest("/search/repositories", {"q": query, "per_page": 100, "page": page})


def _merged(repo: Repo, start: date, end: date) -> tuple[int, list[dict[str, Any]]]:
    query = f"repo:{repo.name} is:pr is:merged merged:{start.isoformat()}..{end.isoformat()}"
    data = _graphql(_SEARCH_PRS, {"q": query, "after": None})["search"]
    total = data["issueCount"]
    if total > _SEARCH_LIMIT and end > start:
        mid = start + (end - start) // 2
        a_total, a = _merged(repo, start, mid)
        b_total, b = _merged(repo, mid + timedelta(days=1), end)
        return a_total + b_total, a + b
    prs = [_pr(node) for node in data["nodes"] if node]
    while data["pageInfo"]["hasNextPage"]:
        data = _graphql(_SEARCH_PRS, {"q": query, "after": data["pageInfo"]["endCursor"]})["search"]
        prs += [_pr(node) for node in data["nodes"] if node]
    return total, prs


def _pr(node: dict[str, Any]) -> dict[str, Any]:
    issues = node["closingIssuesReferences"]
    return {
        "number": node["number"],
        "merged_at": node["mergedAt"],
        "base_ref": node["baseRefName"],
        "merge_commit": (node.get("mergeCommit") or {}).get("oid"),
        "commits": node["commits"]["totalCount"],
        "issue_total": issues["totalCount"],
        "issues": [{"number": i["number"], "state": i["state"], "title": i["title"],
                    "body": i["body"] or ""} for i in issues["nodes"] if i],
        "files_total": node["files"]["totalCount"],
        "files": [{"path": f["path"], "additions": f["additions"], "deletions": f["deletions"]}
                  for f in node["files"]["nodes"] if f],
    }


def _repo(item: dict[str, Any]) -> Repo:
    return Repo(name=item["full_name"], stars=item["stargazers_count"],
                default_branch=item["default_branch"],
                license=(item.get("license") or {}).get("spdx_id") or "",
                topics=tuple(item.get("topics") or ()))


def _dates(months: Months) -> str:
    low = f"{months[0]}-01" if months[0] else "*"
    high = _month_end(months[1]).isoformat() if months[1] else "*"
    return f"{low}..{high}"


def _month_end(month: str) -> date:
    year, mon = map(int, month.split("-"))
    return date(year, mon, calendar.monthrange(year, mon)[1])


def _headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise GitHubError("GITHUB_TOKEN is not set")
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}


def _rest(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return _request("GET", API + path, params=params)


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    body = _request("POST", API + "/graphql", json={"query": query, "variables": variables})
    if body.get("errors"):
        raise GitHubError("graphql: " + "; ".join(str(e.get("message", e)) for e in body["errors"]))
    return body["data"]


def _request(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    """One request, waiting out rate limits and retrying server and connection errors."""
    for attempt in range(6):
        try:
            response = requests.request(method, url, headers=_headers(), timeout=60, **kwargs)
        except requests.RequestException as e:
            error = str(e)
        else:
            if response.status_code == 200:
                return response.json()
            error = f"{response.status_code} {_reason(response)}"
            if response.status_code in (403, 429) and _limited(response):
                time.sleep(_wait(response))
                continue
            if response.status_code < 500:
                raise GitHubError(f"{method} {url.removeprefix(API)}: {error}")
        time.sleep(min(2 ** attempt * 5, 120))
    raise GitHubError(f"{method} {url.removeprefix(API)}: {error}")


def _reason(response: requests.Response) -> str:
    """GitHub's message for a refused request, with those of its errors."""
    try:
        body = response.json()
        errors = [e["message"] for e in body.get("errors") or []
                  if isinstance(e, dict) and "message" in e]
        return "; ".join([body["message"], *errors])
    except (ValueError, KeyError, TypeError, AttributeError):
        return response.text[:300]


def _limited(response: requests.Response) -> bool:
    return (response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers or "rate limit" in response.text.lower())


def _wait(response: requests.Response) -> float:
    if "retry-after" in response.headers:
        return float(response.headers["retry-after"]) + 1
    reset = response.headers.get("x-ratelimit-reset")
    return max(float(reset) - time.time(), 0) + 5 if reset else 60.0
