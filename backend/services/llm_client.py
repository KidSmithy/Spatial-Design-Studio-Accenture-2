"""
Direct Google GenAI client wrapper (Zero ADK).

All structured and free-text Gemini calls across the backend go through this module.
Failures raise LlmCallError (or google.genai.errors.APIError) without swallowing errors.
"""
from __future__ import annotations

import logging
from typing import Optional, Sequence, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from backend.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LlmCallError(RuntimeError):
    """Gemini did not return a usable, schema-valid answer."""

    def __init__(self, message: str, error_code: Optional[str] = None):
        super().__init__(message)
        self.error_code = error_code


class LlmClient:
    def __init__(self) -> None:
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            if not settings.GEMINI_API_KEY:
                raise LlmCallError("GEMINI_API_KEY is not configured.", error_code="NO_API_KEY")
            self._client = genai.Client(api_key=settings.GEMINI_API_KEY)
        return self._client

    async def generate_structured(
        self,
        parts: Sequence[types.Part],
        schema: Type[T],
        system_instruction: str,
        model: Optional[str] = None,
        label: str = "gemini",
        temperature: float = 0.0,
    ) -> T:
        """Run one direct Gemini call returning strict Pydantic-validated JSON."""
        target_model = model or settings.GEMINI_MODEL
        client = self._get_client()
        contents = [types.Content(role="user", parts=list(parts))]
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=temperature,
        )

        last_err: Optional[Exception] = None
        for attempt in (1, 2):
            try:
                resp = await client.aio.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=config,
                )
            except genai_errors.APIError:
                raise
            except Exception as exc:
                raise LlmCallError(f"{label} call failed: {exc}") from exc

            raw_text = (resp.text or "").strip()
            if not raw_text:
                last_err = LlmCallError(f"{label} returned an empty response")
                continue
            try:
                return schema.model_validate_json(raw_text)
            except ValidationError as exc:
                last_err = LlmCallError(
                    f"{label} returned output that does not match {schema.__name__}: {exc}. Raw: {raw_text[:400]}"
                )
                if attempt == 2:
                    raise last_err from exc
                logger.warning("%s: schema mismatch on attempt 1, retrying once", label)
        raise last_err or LlmCallError(f"{label} failed without response")

    async def generate_text(
        self,
        prompt: str,
        system_instruction: str,
        model: Optional[str] = None,
        label: str = "gemini_text",
        temperature: float = 0.0,
    ) -> str:
        """Run one direct Gemini text call."""
        target_model = model or settings.GEMINI_MODEL
        client = self._get_client()
        try:
            resp = await client.aio.models.generate_content(
                model=target_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=temperature,
                ),
            )
        except genai_errors.APIError:
            raise
        except Exception as exc:
            raise LlmCallError(f"{label} call failed: {exc}") from exc
        text = (resp.text or "").strip()
        if not text:
            raise LlmCallError(f"{label} returned an empty response")
        return text


llm_client = LlmClient()
