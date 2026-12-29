"""Talks to a language model.

Any provider with an OpenAI-style API works: free ones, paid ones, or a model on your own computer. The rest
of Viva only knows `ask`: it wants an answer in a certain shape, and gets that shape or an error.
"""

import json
import logging
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)
Shape = TypeVar("Shape", bound=BaseModel)

TRY_AGAIN = {408, 409, 429, 500, 502, 503, 504, 529}


class ModelError(Exception):
    """The model can't be used right now, or doesn't give a usable answer."""


@dataclass(frozen=True)
class Call:
    """What one request cost. Written down for every request, also for the ones that failed."""

    purpose: str
    model: str
    tokens_in: int
    tokens_out: int
    seconds: float
    ok: bool


class Model(Protocol):
    def ask(self, purpose: str, system: str, user: str, shape: type[Shape]) -> Shape: ...


def _json_in(text: str) -> str:
    """Some models think out loud or wrap their JSON in ``` even when told not to."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.S)
    return fenced[1] if fenced else text


class HttpModel:
    def __init__(
        self,
        base_url: str,
        model: str,
        key: str = "",
        *,
        timeout: float = 60,
        attempts: int = 3,
        record: Callable[[Call], None] = lambda call: None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._client = client or httpx.Client(timeout=timeout)
        self._attempts = attempts
        self._record = record
        self._sleep = sleep

    def ask(self, purpose: str, system: str, user: str, shape: type[Shape]) -> Shape:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        problem = ""
        for _ in range(2):  # a second chance, with an explanation of what was wrong
            text = self._send(purpose, messages, shape)
            try:
                return shape.model_validate_json(_json_in(text))
            except ValidationError as error:
                problem = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()[:5])
                log.warning("%s: answer has the wrong shape: %s", purpose, problem)
                messages += [
                    {"role": "assistant", "content": text[:4000]},
                    {
                        "role": "user",
                        "content": f"That doesn't fit the JSON schema. {problem}. Answer again.",
                    },
                ]
        raise ModelError(f"The model gave no usable answer ({problem})")

    def _send(self, purpose: str, messages: list[dict], shape: type[BaseModel]) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": shape.__name__, "schema": shape.model_json_schema()},
            },
        }
        reason = ""
        for attempt in range(self._attempts):
            started = time.perf_counter()
            wait = 2**attempt * (0.5 + random.random())  # noqa: S311 - only spreads the retries out
            usage, text = {}, None
            try:
                response = self._client.post(self._url, json=body, headers=self._headers)
                if response.status_code == 200:
                    data = response.json()
                    usage = data.get("usage") or {}
                    text = data["choices"][0]["message"]["content"] or ""
                    return text
                reason = f"status {response.status_code}"
                if response.status_code not in TRY_AGAIN:
                    # Not the whole answer: it can repeat what was sent
                    raise ModelError(f"The model refused the request ({reason})")
                try:
                    wait = min(float(response.headers.get("retry-after", wait)), 20)
                except ValueError:
                    pass
            except httpx.HTTPError as error:
                reason = type(error).__name__
            except (json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
                reason = f"unreadable answer, {type(error).__name__}"
            finally:
                self._record(
                    Call(
                        purpose,
                        self.model,
                        usage.get("prompt_tokens", 0),
                        usage.get("completion_tokens", 0),
                        time.perf_counter() - started,
                        text is not None,
                    )
                )
            if attempt + 1 < self._attempts:
                self._sleep(wait)
        raise ModelError(f"The model doesn't answer ({reason})")
