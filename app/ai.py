"""The only module that calls the AI: Groq's chat API, over HTTPS with httpx.

The API key is read from .env and is never printed, logged or put in an error
message. The model name also comes from .env, so it can change without code
edits. Every failure becomes an AIError with a message written for a person.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import TypeVar

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parent.parent
URL = "https://api.groq.com/openai/v1/chat/completions"
T = TypeVar("T", bound=BaseModel)
RETRY_CODES = {429, 500, 502, 503, 504}  # busy or rate-limited: worth another try
RETRY_WAITS = (5, 20)  # seconds before the 2nd and 3rd attempts


class AIError(Exception):
    """A problem talking to the AI, with a message safe to show.

    kind is one of: setup (key or model name missing), rate_limit, timeout,
    refused (key rejected), model, request, server, network, reply.
    """

    def __init__(self, message: str, kind: str = "server"):
        super().__init__(message)
        self.kind = kind


def _setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise AIError(f"{name} is not set. Add it to the .env file (see .env.example).", "setup")
    return value


class Groq:
    def __init__(self, timeout_seconds: float = 120, retry_waits: tuple[float, ...] | None = None,
                 reasoning: str = "low"):
        """reasoning: how long gpt-oss models think before answering (low,
        medium or high). Low keeps chat answers fast."""
        load_dotenv(ROOT / ".env")
        key = os.getenv("GROQ_API_KEY", "").strip()
        if not key:
            raise AIError("No Groq API key found. Put GROQ_API_KEY=your-key in the .env file "
                          "(copy .env.example to .env first).", "setup")
        self.answer_model = _setting("GROQ_ANSWER_MODEL")
        self.retry_waits = RETRY_WAITS if retry_waits is None else tuple(retry_waits)
        self.reasoning = reasoning
        self._http = httpx.Client(timeout=timeout_seconds,
                                  headers={"Authorization": f"Bearer {key}"})

    def _post(self, body: dict) -> dict:
        """Send one request, retrying busy and rate-limit errors."""
        waits = self.retry_waits
        for attempt in range(len(waits) + 1):
            try:
                response = self._http.post(URL, json=body)
                if response.status_code == 200:
                    return response.json()
                code = response.status_code
                message, kind = _api_error_message(code, self.answer_model), _api_error_kind(code)
                if code == 400 and _error_code(response) == "json_validate_failed":
                    message, kind = "The AI's reply was not in the expected format.", "reply"
                retry = code in RETRY_CODES
            except httpx.TimeoutException:
                message, kind, retry = "The AI took too long to reply. Try again in a minute.", "timeout", True
            except (httpx.HTTPError, ValueError) as e:  # network problems, or a reply that is not JSON
                message, kind, retry = (f"Could not reach Groq ({type(e).__name__}). "
                                        "Check the internet connection."), "network", False
            if not retry or attempt == len(waits):
                raise AIError(message, kind) from None
            time.sleep(waits[attempt])

    def generate_json(self, system: str, prompt: str, schema: type[T]) -> T:
        """Ask the answer model for JSON matching a Pydantic schema."""
        instructions = (system + "\n\nReply with one JSON object only, following this JSON schema:\n"
                        + json.dumps(schema.model_json_schema()))
        body = {
            "model": self.answer_model,
            "messages": [{"role": "system", "content": instructions},
                         {"role": "user", "content": prompt}],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        if self.answer_model.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = self.reasoning
        data = self._post(body)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise AIError("The AI's reply was not in the expected format.", "reply") from None
        if choice.get("finish_reason") == "length":
            raise AIError("The AI's reply was cut off before it finished.", "reply")
        if not text:
            raise AIError("The AI returned an empty reply.", "reply")
        try:
            return schema.model_validate_json(text)
        except ValidationError:
            raise AIError("The AI's reply was not in the expected format.", "reply") from None


def _error_code(response: httpx.Response) -> str:
    try:
        return str(response.json().get("error", {}).get("code", ""))
    except (ValueError, AttributeError):
        return ""


def _api_error_message(code: int, model: str) -> str:
    if code == 429:
        return "Groq's rate limit was reached. Wait a minute, then try again."
    if code in (401, 403):
        return "Groq refused the API key. Check GROQ_API_KEY in .env."
    if code == 404:
        return f"Groq has no model called '{model}'. Check GROQ_ANSWER_MODEL in .env."
    if code == 413:
        return "The request is too large for Groq's limits (the free tier allows few tokens a minute)."
    if code == 400:
        return "Groq could not process the request."
    if code >= 500:
        return f"Groq had a server problem ({code}). Try again later."
    return f"Groq returned an error ({code})."


def _api_error_kind(code: int) -> str:
    return {429: "rate_limit", 401: "refused", 403: "refused", 404: "model",
            400: "request", 413: "request"}.get(code, "server" if code >= 500 else "request")
