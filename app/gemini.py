"""The only module that calls Gemini (google-genai library).

The API key is read from .env and is never printed, logged or put in an error
message. Model names also come from .env, so they can change without code edits.
Every failure becomes a GeminiError with a message written for a person.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parent.parent
T = TypeVar("T", bound=BaseModel)
RETRY_CODES = {429, 500, 502, 503, 504}  # busy or rate-limited: worth another try
RETRY_WAITS = (5, 20)  # seconds before the 2nd and 3rd attempts


class GeminiError(Exception):
    """A problem talking to Gemini, with a message safe to show."""


def _setting(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise GeminiError(f"{name} is not set. Add it to the .env file (see .env.example).")
    return value


class Gemini:
    def __init__(self, timeout_seconds: int = 120):
        load_dotenv(ROOT / ".env")
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise GeminiError(
                "No Gemini API key found. Put GEMINI_API_KEY=your-key in the .env file "
                "(copy .env.example to .env first)."
            )
        self.answer_model = _setting("GEMINI_ANSWER_MODEL")
        from google import genai  # imported here so tests never need the library's network code
        from google.genai import types

        self._types = types
        self._client = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=timeout_seconds * 1000)
        )

    def generate_json(self, system: str, prompt: str, schema: type[T]) -> T:
        """Ask the answer model for JSON matching a Pydantic schema."""
        from google.genai import errors

        config = self._types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            temperature=0,
        )
        for attempt in range(len(RETRY_WAITS) + 1):
            try:
                response = self._client.models.generate_content(
                    model=self.answer_model, contents=prompt, config=config
                )
                break
            except errors.APIError as e:
                message, retry = _api_error_message(e.code, self.answer_model), e.code in RETRY_CODES
            except Exception as e:  # network problems, including timeouts
                if "timeout" in type(e).__name__.lower():
                    message, retry = "Gemini took too long to reply. Try again in a minute.", True
                else:
                    message, retry = (f"Could not reach Gemini ({type(e).__name__}). "
                                      "Check the internet connection."), False
            if not retry or attempt == len(RETRY_WAITS):
                raise GeminiError(message) from None
            time.sleep(RETRY_WAITS[attempt])

        text = response.text
        if not text:
            raise GeminiError("Gemini returned an empty reply (it may have been blocked).")
        try:
            return schema.model_validate_json(text)
        except ValidationError:
            raise GeminiError("Gemini's reply was not in the expected format.") from None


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
