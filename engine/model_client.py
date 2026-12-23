"""The only place that talks to an AI model. Both services are used through `complete`.

Request formats, checked on 23 December 2026:
Gemini: https://generativelanguage.googleapis.com/$discovery/rest?version=v1beta
Groq:   the official `groq` Python package 1.7.0 (types/chat/completion_create_params.py)
"""

import http.client
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable
from typing import Any, Literal, Protocol

from pydantic import BaseModel

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 90
SWITCH_SECONDS = 30  # how long to wait for the main model when a backup is ready
REST_SECONDS = 60  # how long the main model is left alone after its service failed
MAX_OUTPUT_TOKENS = 8192  # includes the model's own thinking
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class ModelReply(BaseModel):
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    switched_because: str | None = None  # why the backup answered instead of the main model


class ModelServiceError(Exception):
    """The service gave no usable reply. The message is safe to show: it never has the key."""


class ModelClient(Protocol):
    model: str

    def complete(self, system: str, prompt: str) -> ModelReply:
        """Send the instructions and the prompt. Raise `ModelServiceError` if it fails."""
        ...


class Pace:
    """Waits before a request that would go over the free limits. Meant for long test runs."""

    def __init__(
        self,
        requests: int = 30,
        input_tokens: int = 16_000,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.requests, self.input_tokens = requests, input_tokens
        self.clock, self.sleep = clock, sleep
        self.sent: deque[tuple[float, int]] = deque()

    def wait(self, tokens: int) -> None:
        """Sleep until one more request of this size fits in the last 60 seconds."""
        while True:
            now = self.clock()
            while self.sent and now - self.sent[0][0] >= 60:
                self.sent.popleft()
            used = sum(size for _, size in self.sent)
            fits = len(self.sent) < self.requests and used + tokens <= self.input_tokens
            if fits or not self.sent:
                self.sent.append((now, tokens))
                return
            self.sleep(max(0.05, 60 - (now - self.sent[0][0])))


def estimate_tokens(text: str) -> int:
    """Guess the size of a prompt. Digits and signs count one each, so ids are not cheap."""
    pieces = re.findall(r"[^\W\d_]+|\d|[^\w\s]|\n", text)
    return sum(1 + (len(piece) - 1) // 7 for piece in pieces)


def _key(name: str) -> str:
    key = os.environ.get(name, "").strip()
    if not key:
        raise ModelServiceError(f"{name} is not set. Set it in this terminal, then try again.")
    # Checked here because Python's own error for a malformed header prints the key.
    if not all("!" <= character <= "~" for character in key):
        raise ModelServiceError(f"{name} has a space or unusual character. Copy it again.")
    return key


def _names_the_key(error: urllib.error.HTTPError) -> bool:
    """Google reports a wrong key as error 400. The body is read here but never shown."""
    try:
        return b"API_KEY_INVALID" in error.read()
    except (OSError, http.client.HTTPException):
        return False


def _post(
    service: str, url: str, headers: dict[str, str], body: dict[str, Any], timeout: float
) -> dict[str, Any]:
    """Send JSON and return the JSON reply. Every failure becomes a `ModelServiceError`."""
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        # Some services refuse Python's default User-Agent.
        headers={"Content-Type": "application/json", "User-Agent": "python-client"} | headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            message = f"{service} says the free limit is used up (error 429). Wait a minute."
        elif error.code in (401, 403) or _names_the_key(error):
            message = f"{service} did not accept the API key (error {error.code})."
        else:
            message = f"{service} answered with error {error.code}. Try again in a minute."
        raise ModelServiceError(message) from None
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            message = f"{service} did not answer within {timeout:g} seconds."
        else:
            message = f"{service} could not be reached. Check the internet connection."
        raise ModelServiceError(message) from None
    except ValueError:
        raise ModelServiceError(f"{service} sent a reply that is not valid JSON.") from None
    if not isinstance(payload, dict):
        raise ModelServiceError(f"{service} sent a reply of an unknown shape.")
    return payload


def _finished(service: str, text: object, reason: object, expected: str) -> str:
    """Return the text, or refuse one that is empty or was cut off."""
    if not isinstance(text, str) or not text.strip() or reason != expected:
        raise ModelServiceError(f"{service} sent no complete reply (reason: {reason}).")
    return text


class GeminiClient:
    """Gemma through the Gemini API."""

    def __init__(
        self,
        model: str = "gemma-4-31b-it",
        timeout: float = TIMEOUT_SECONDS,
        pace: Pace | None = None,
        thinking: Literal["MINIMAL", "HIGH"] = "MINIMAL",
    ) -> None:
        self.model, self.timeout, self.pace, self.thinking = model, timeout, pace, thinking

    def complete(self, system: str, prompt: str) -> ModelReply:
        headers = {"x-goog-api-key": _key("GEMINI_API_KEY")}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
                "thinkingConfig": {"thinkingLevel": self.thinking},
            },
        }
        if self.pace:
            self.pace.wait(estimate_tokens(system + prompt))
        url = GEMINI_URL.format(model=self.model)
        payload = _post("Gemini", url, headers, body, self.timeout)
        try:
            candidate = (payload.get("candidates") or [{}])[0]
            parts = candidate.get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            usage = payload.get("usageMetadata", {})
            return ModelReply(
                text=_finished("Gemini", text, candidate.get("finishReason"), "STOP"),
                model=self.model,
                input_tokens=usage.get("promptTokenCount"),
                output_tokens=usage.get("candidatesTokenCount"),
            )
        except (AttributeError, IndexError, TypeError, ValueError):
            raise ModelServiceError("Gemini sent a reply of an unknown shape.") from None


class GroqClient:
    """The backup model, through Groq."""

    def __init__(
        self,
        model: str = "openai/gpt-oss-120b",
        timeout: float = TIMEOUT_SECONDS,
        pace: Pace | None = None,
    ) -> None:
        self.model, self.timeout, self.pace = model, timeout, pace

    def complete(self, system: str, prompt: str) -> ModelReply:
        headers = {"Authorization": f"Bearer {_key('GROQ_API_KEY')}"}
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_completion_tokens": MAX_OUTPUT_TOKENS,
            "include_reasoning": False,
        }
        if self.pace:
            self.pace.wait(estimate_tokens(system + prompt))
        payload = _post("Groq", GROQ_URL, headers, body, self.timeout)
        try:
            choice = (payload.get("choices") or [{}])[0]
            text = choice.get("message", {}).get("content")
            usage = payload.get("usage") or {}
            return ModelReply(
                text=_finished("Groq", text, choice.get("finish_reason"), "stop"),
                model=self.model,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
            )
        except (AttributeError, IndexError, TypeError, ValueError):
            raise ModelServiceError("Groq sent a reply of an unknown shape.") from None


class BackupClient:
    """Asks the main model first, and the backup, if there is one, when that service fails.

    A wrong program is not a service failure, so it never causes a switch. After a failure
    the main model is left alone for a minute, so a retry does not wait for it again.
    """

    def __init__(
        self,
        main: ModelClient,
        backup: ModelClient | None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.main, self.backup, self.clock = main, backup, clock
        self.model = main.model
        self.failure = ""
        self.rest_until: float | None = None

    def complete(self, system: str, prompt: str) -> ModelReply:
        rested = self.rest_until is None or self.clock() >= self.rest_until
        if rested or self.backup is None:
            try:
                reply = self.main.complete(system, prompt)
            except ModelServiceError as error:
                self.failure = str(error)
                self.rest_until = self.clock() + REST_SECONDS
            else:
                self.rest_until = None
                return reply
        because = self.failure
        if self.backup is None:
            raise ModelServiceError(because)
        try:
            reply = self.backup.complete(system, prompt)
        except ModelServiceError as error:
            raise ModelServiceError(f"{because} The backup failed too: {error}") from None
        return reply.model_copy(update={"switched_because": because})


SERVICES: dict[str, tuple[type[GeminiClient] | type[GroqClient], str]] = {
    "gemini": (GeminiClient, "GEMINI_API_KEY"),
    "groq": (GroqClient, "GROQ_API_KEY"),
}


def model_order() -> list[str]:
    """Read MODEL_ORDER, such as "groq,gemini". Without it, or if it is wrong, Gemini is first."""
    text = os.environ.get("MODEL_ORDER", "")
    names = [name.strip().casefold() for name in text.split(",") if name.strip()]
    if any(name not in SERVICES for name in names):
        log.warning("MODEL_ORDER may only name gemini and groq. The usual order is used.")
        names = []
    return list(dict.fromkeys([*names, *SERVICES]))


def default_client() -> BackupClient:
    """The two services in the chosen order. The second is used only when its key is set."""
    (first, _), (second, key) = (SERVICES[name] for name in model_order())
    backup = second() if os.environ.get(key, "").strip() else None
    return BackupClient(first(timeout=SWITCH_SECONDS), backup)
