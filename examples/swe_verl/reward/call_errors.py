"""Tool calls that Arktor 0.6.0 rejects before running them."""

from __future__ import annotations

import re
from typing import Any

from rllm.types import Episode

_WRAPPED = re.compile(r"Tool '[^']*' error: (?P<message>.*)", re.DOTALL)
_UNWRAPPED = re.compile(r"Error: (?P<message>.*)", re.DOTALL)

_MESSAGES = (
    # unknown tool
    r"Tool '[^']*' not found\.",
    # missing, unexpected or wrongly typed arguments
    r"[\w.]+\(\) missing \d+ required (?:positional|keyword-only) arguments?",
    r"[\w.]+\(\) got an unexpected keyword argument",
    r"[\w.]+\(\) got multiple values for argument",
    r"'[<>]=?' not supported between instances of",
    r"invalid literal for int\(\) with base 10: ",
    r"'\w+' object has no attribute 'strip'",
    # empty or invalid values
    r"(?:file_path|command|pattern|query|url|target|paper_id) cannot be empty",
    r"(?:limit|max_results) must be a positive integer\.",
    r"(?:offset|context) must be non-negative\.",
    r"timeout must be greater than 0",
    r"invalid (?:regex|glob) pattern: ",
    r"glob pattern must not contain '\.\.' path segments",
    r"old_string cannot be empty\.",
    r"old_string and new_string are identical\.",
    r"'todos' must be a list\.",
    r"\d+ validation error\(s\): ",
    r"'(?:description|prompt|agent_type|model)' is required and cannot be empty\.",
    r"Unknown (?:model selection|agent_type|action)",
    r"unknown (?:source|mode) ",
    r"(?:skill_name|name) is required",
    r"(?:description|content) is required for save",
    r"task_id is required for ",
    r"Invalid (?:action|scope|type|name): ",
    r"Name '.*' is reserved\.",
)
_CALL_ERROR = re.compile("|".join(f"(?:{message})" for message in _MESSAGES), re.DOTALL)


def is_call_error(text: str) -> bool:
    """Whether a tool message reports a rejected call."""
    match = _WRAPPED.match(text) or _UNWRAPPED.match(text)
    return match is not None and _CALL_ERROR.match(match["message"]) is not None


def count_call_errors(episode: Episode) -> int:
    """Rejected calls in a rollout. A tool result reappears in every later prompt of its agent and
    in the prompt of a compaction, so each call is counted once by its ``tool_call_id``."""
    rejected: set[str] = set()
    for trajectory in episode.trajectories:
        for step in trajectory.steps:
            for message in step.chat_completions:
                if message.get("role") == "tool" and is_call_error(_text(message.get("content"))):
                    rejected.add(message.get("tool_call_id", ""))
    return len(rejected)


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""
