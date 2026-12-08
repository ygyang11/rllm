"""Calls to an OpenAI-compatible endpoint whose replies are validated into a model."""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass
from typing import TypeVar

import openai
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

_RETRYABLE = (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError,
              openai.InternalServerError)
_FATAL = (openai.AuthenticationError, openai.PermissionDeniedError, openai.NotFoundError)


@dataclass(frozen=True)
class Endpoint:
    model: str
    base_url: str
    api_key: str


class FatalLLMError(RuntimeError):
    """A failure every call would repeat: the key or the model is wrong."""


class LLM:
    """Replies validated into a model: the schema goes into the prompt, the reply is asked for as
    a JSON object, and one that fails validation is asked again with the errors; retryable
    errors back off and retry."""

    def __init__(self, endpoint: Endpoint, *, max_retries: int = 4, timeout: float = 180.0) -> None:
        self._ep = endpoint
        self._max_retries = max_retries
        self._client = openai.OpenAI(base_url=endpoint.base_url, api_key=endpoint.api_key or "-",
                                     timeout=timeout, max_retries=0)

    def complete(self, prompt: str, out: type[T], *,
                 system: str | None = None) -> tuple[T, dict[str, int]]:
        """The reply as out, and the tokens all attempts used ({input, cached, output}). Raises
        FatalLLMError, or RuntimeError when the attempts run out or the request is refused."""
        schema = json.dumps(out.model_json_schema(), ensure_ascii=False)
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": (
            f"{prompt}\n\nRespond with a single JSON object that conforms exactly to this JSON "
            f"Schema, with no other text:\n{schema}")})
        tokens = {"input": 0, "cached": 0, "output": 0}
        last: Exception | None = None
        for attempt in range(self._max_retries + 1):
            content = ""
            try:
                response = self._client.chat.completions.create(
                    model=self._ep.model, messages=messages,           # type: ignore[arg-type]
                    response_format={"type": "json_object"})
                _count(tokens, response.usage)
                content = response.choices[0].message.content or ""
                return out.model_validate_json(content), tokens
            except _FATAL as e:
                raise FatalLLMError(f"{self._ep.base_url} ({self._ep.model}): {e}") from e
            except _RETRYABLE as e:
                last = e
            except openai.APIError as e:
                raise RuntimeError(f"{self._ep.base_url} ({self._ep.model}): {e}") from e
            except ValidationError as e:
                last = e
                if content.strip():
                    messages += [{"role": "assistant", "content": content},
                                 {"role": "user", "content": (
                                     f"That reply failed validation:\n{e}\n\nReturn the corrected, "
                                     "complete JSON object only.")}]
            if attempt < self._max_retries:
                time.sleep(min(2 ** attempt, 30) + random.uniform(0, 1))
        raise RuntimeError(f"no valid reply after {self._max_retries + 1} attempts "
                           f"({self._ep.model}): {last}")


def _count(tokens: dict[str, int], usage: object) -> None:
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    tokens["input"] += getattr(usage, "prompt_tokens", 0) or 0
    tokens["output"] += getattr(usage, "completion_tokens", 0) or 0
    tokens["cached"] += (getattr(details, "cached_tokens", 0) or 0) if details else 0
