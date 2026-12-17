"""The only module that calls Gemini (google-genai library).

The API key is read from .env and is never printed, logged or put in an error
message. Model names also come from .env, so they can change without code edits.
Every failure becomes a GeminiError with a message written for a person.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Callable, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parent.parent
T = TypeVar("T", bound=BaseModel)
RETRY_CODES = {429, 500, 502, 503, 504}  # busy or rate-limited: worth another try
RETRY_WAITS = (5, 20)  # seconds before the 2nd and 3rd attempts
EMBED_BATCH = 50  # texts per embedding request (the API accepts up to 100)


class GeminiError(Exception):
    """A problem talking to Gemini, with a message safe to show.

    kind is one of: setup (key or model name missing), rate_limit, timeout,
    refused (key rejected), model, request, server, network, reply.
    """

    def __init__(self, message: str, kind: str = "server"):
        super().__init__(message)
        self.kind = kind


def _setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise GeminiError(f"{name} is not set. Add it to the .env file (see .env.example).", "setup")
    return value


class Gemini:
    def __init__(self, timeout_seconds: float = 120, retry_waits: tuple[float, ...] | None = None):
        load_dotenv(ROOT / ".env")
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise GeminiError(
                "No Gemini API key found. Put GEMINI_API_KEY=your-key in the .env file "
                "(copy .env.example to .env first).", "setup"
            )
        self.answer_model = _setting("GEMINI_ANSWER_MODEL")
        self.retry_waits = RETRY_WAITS if retry_waits is None else tuple(retry_waits)
        # Only needed for the search index, so a missing name is reported when used.
        self.embedding_model = os.getenv("GEMINI_EMBEDDING_MODEL", "").strip()
        from google import genai  # imported here so tests never need the library's network code
        from google.genai import types

        self._types = types
        self._client = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=int(timeout_seconds * 1000))
        )

    def _call(self, request: Callable, model: str):
        """Run one API request, retrying busy and rate-limit errors twice."""
        from google.genai import errors

        waits = self.retry_waits
        for attempt in range(len(waits) + 1):
            try:
                return request()
            except errors.APIError as e:
                message, kind = _api_error_message(e.code, model), _api_error_kind(e.code)
                retry = e.code in RETRY_CODES
            except Exception as e:  # network problems, including timeouts
                if "timeout" in type(e).__name__.lower():
                    message, kind, retry = "Gemini took too long to reply. Try again in a minute.", "timeout", True
                else:
                    message, kind, retry = (f"Could not reach Gemini ({type(e).__name__}). "
                                            "Check the internet connection."), "network", False
            if not retry or attempt == len(waits):
                raise GeminiError(message, kind) from None
            time.sleep(waits[attempt])

    def generate_json(self, system: str, prompt: str, schema: type[T]) -> T:
        """Ask the answer model for JSON matching a Pydantic schema."""
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            temperature=0,
        )
        response = self._call(
            lambda: self._client.models.generate_content(
                model=self.answer_model, contents=prompt, config=config),
            self.answer_model,
        )
        text = response.text
        if not text:
            raise GeminiError("Gemini returned an empty reply (it may have been blocked).", "reply")
        try:
            return schema.model_validate_json(text)
        except ValidationError:
            raise GeminiError("Gemini's reply was not in the expected format.", "reply") from None

    def embed(self, texts: list[str], task: str) -> list[list[float]]:
        """Embedding vectors for texts. task is RETRIEVAL_DOCUMENT for passages
        and RETRIEVAL_QUERY for questions."""
        model = self.embedding_model or _setting("GEMINI_EMBEDDING_MODEL")
        config = self._types.EmbedContentConfig(task_type=task)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH):
            batch = texts[start:start + EMBED_BATCH]
            response = self._call(
                lambda: self._client.models.embed_content(model=model, contents=batch, config=config),
                model,
            )
            got = [list(e.values or []) for e in (response.embeddings or [])]
            if len(got) != len(batch) or not all(got):
                raise GeminiError("Gemini returned the wrong number of embeddings.", "reply")
            vectors.extend(got)
        return vectors


def _api_error_message(code: int, model: str) -> str:
    if code == 429:
        return "Gemini's rate limit was reached. Wait a minute, then try again."
    if code in (401, 403):
        return "Gemini refused the API key. Check GEMINI_API_KEY in .env."
    if code == 404:
        return f"Gemini has no model called '{model}'. Check the model name in .env."
    if code == 400:
        return "Gemini could not process the request (it may be too large)."
    if code >= 500:
        return f"Gemini had a server problem ({code}). Try again later."
    return f"Gemini returned an error ({code})."


def _api_error_kind(code: int) -> str:
    return {429: "rate_limit", 401: "refused", 403: "refused", 404: "model", 400: "request"}.get(
        code, "server" if code >= 500 else "request")
