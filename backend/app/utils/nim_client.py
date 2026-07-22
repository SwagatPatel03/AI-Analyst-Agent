"""Production NVIDIA NIM client for OpenAI-compatible chat completions."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx
from pydantic import TypeAdapter, ValidationError

from app.config import settings


@dataclass(frozen=True)
class NIMResponse:
    text: str


class NIMResponseError(RuntimeError):
    """A model returned a response that did not match the NIM API contract."""


class NIMModelsFailedError(RuntimeError):
    """Neither the primary nor fallback model produced a usable response."""


class NIMChatSession:
    def __init__(self, client: "NIMClient", history: Optional[List[Dict[str, str]]] = None):
        self.client = client
        self.history = list(history or [])

    def send_message(self, content: str) -> NIMResponse:
        self.history.append({"role": "user", "content": content})
        answer = self.client.chat_completion(self.history)
        self.history.append({"role": "assistant", "content": answer})
        return NIMResponse(answer)


class NIMGenerationModel:
    """Small adapter for legacy call sites that expect ``generate_content``."""

    def __init__(self, client: "NIMClient"):
        self.client = client

    def generate_content(
        self,
        prompt: str,
        generation_config: Optional[Dict[str, Any]] = None,
    ) -> NIMResponse:
        config = generation_config or {}
        answer = self.client.chat_completion(
            [{"role": "user", "content": prompt}],
            temperature=float(
                config.get("temperature", settings.NIM_FINANCIAL_TEMPERATURE)
            ),
            max_tokens=int(config.get("max_output_tokens", 4096)),
        )
        return NIMResponse(answer)

    def start_chat(self, history: Optional[List[Dict[str, str]]] = None) -> NIMChatSession:
        return NIMChatSession(self.client, history)


class NIMClient:
    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
        request_timeout: Optional[float] = None,
        financial_temperature: Optional[float] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        self.api_key = api_key if api_key is not None else settings.NIM_API_KEY
        self.base_url = (base_url or settings.NIM_BASE_URL).rstrip("/")
        self.model = model or settings.NIM_MODEL
        self.fallback_model = fallback_model or settings.NIM_FALLBACK_MODEL
        self.request_timeout = float(
            request_timeout
            if request_timeout is not None
            else settings.NIM_REQUEST_TIMEOUT_SECONDS
        )
        self.financial_temperature = float(
            financial_temperature
            if financial_temperature is not None
            else settings.NIM_FINANCIAL_TEMPERATURE
        )
        if self.request_timeout <= 0:
            raise ValueError("NIM request timeout must be greater than zero")
        if not 0 <= self.financial_temperature <= 1:
            raise ValueError("NIM financial temperature must be between zero and one")
        self.http_client = http_client
        self.generation_model = NIMGenerationModel(self)

    def _require_configuration(self) -> None:
        if not self.api_key or self.api_key == "not-configured":
            raise RuntimeError("NIM_API_KEY is not configured")

    def _model_candidates(self) -> List[tuple[str, str]]:
        candidates = [("primary", self.model)]
        if self.fallback_model and self.fallback_model != self.model:
            candidates.append(("fallback", self.fallback_model))
        return candidates

    @staticmethod
    def _failure_summary(exc: Exception) -> str:
        if isinstance(exc, httpx.TimeoutException):
            return "request timed out"
        if isinstance(exc, httpx.HTTPStatusError):
            return f"HTTP {exc.response.status_code}"
        return str(exc) or exc.__class__.__name__

    @staticmethod
    def _combined_failure_message(failures: List[tuple[str, str, str]]) -> str:
        detail = "; ".join(
            f"{role} model '{model}': {reason}" for role, model, reason in failures
        )
        return f"NVIDIA NIM primary and fallback models failed ({detail})"

    def _request_completion(
        self,
        messages: List[Dict[str, str]],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        top_p: float,
        json_mode: bool = False,
    ) -> str:
        body: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        if self.http_client is None:
            self.http_client = httpx.Client(timeout=self.request_timeout)
        response = self.http_client.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=body,
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise NIMResponseError(
                "NVIDIA NIM returned an invalid chat-completion envelope"
            ) from exc
        if not isinstance(content, str) or not content.strip():
            raise NIMResponseError("NVIDIA NIM returned an empty chat completion")
        return content

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        context: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: int = 1500,
        top_p: float = 0.7,
    ) -> str:
        self._require_configuration()
        request_messages = [dict(message) for message in messages]
        if context:
            request_messages.insert(
                0,
                {
                    "role": "system",
                    "content": f"Context: {context}\n\nAnswer questions based on this financial data.",
                },
            )

        failures: List[tuple[str, str, str]] = []
        for role, model in self._model_candidates():
            try:
                return self._request_completion(
                    request_messages,
                    model=model,
                    temperature=(
                        self.financial_temperature
                        if temperature is None
                        else temperature
                    ),
                    max_tokens=max_tokens,
                    top_p=top_p,
                )
            except (httpx.HTTPError, NIMResponseError) as exc:
                failures.append((role, model, self._failure_summary(exc)))

        raise NIMModelsFailedError(self._combined_failure_message(failures))

    @staticmethod
    def _parse_structured_response(content: str, schema: TypeAdapter[Any]) -> Any:
        """Parse an exact JSON object and validate it strictly against ``schema``."""
        try:
            payload = json.loads(content)
        except json.JSONDecodeError as exc:
            raise NIMResponseError(
                "invalid structured output: response was not strict JSON"
            ) from exc
        if not isinstance(payload, dict):
            raise NIMResponseError(
                "invalid structured output: top-level JSON value must be an object"
            )
        try:
            return schema.validate_python(payload, strict=True)
        except ValidationError as exc:
            raise NIMResponseError(
                "invalid structured output: JSON did not match the required schema"
            ) from exc

    def structured_completion(
        self,
        messages: List[Dict[str, str]],
        *,
        schema: TypeAdapter[Any],
        max_tokens: int = 800,
    ) -> Any:
        """Return schema-validated JSON, retrying the primary once before Nano."""
        self._require_configuration()
        schema_json = json.dumps(schema.json_schema(), separators=(",", ":"))
        base_messages = [
            {
                "role": "system",
                "content": (
                    "Return exactly one JSON object with no markdown or prose. "
                    f"It must match this JSON Schema: {schema_json}"
                ),
            },
            *[dict(message) for message in messages],
        ]
        failures: List[tuple[str, str, str]] = []

        for role, model in self._model_candidates():
            attempts = 2 if role == "primary" else 1
            request_messages = list(base_messages)
            for attempt in range(attempts):
                try:
                    content = self._request_completion(
                        request_messages,
                        model=model,
                        temperature=self.financial_temperature,
                        max_tokens=max_tokens,
                        top_p=0.7,
                        json_mode=True,
                    )
                except (httpx.HTTPError, NIMResponseError) as exc:
                    failures.append((role, model, self._failure_summary(exc)))
                    break

                try:
                    return self._parse_structured_response(content, schema)
                except NIMResponseError as exc:
                    if attempt + 1 == attempts:
                        failures.append((role, model, str(exc)))
                        break
                    request_messages = [
                        *base_messages,
                        {"role": "assistant", "content": content[:4000]},
                        {
                            "role": "user",
                            "content": (
                                "The previous response was invalid. Correct it and return "
                                "exactly one JSON object matching the schema."
                            ),
                        },
                    ]

        raise NIMModelsFailedError(self._combined_failure_message(failures))


nim_client = NIMClient()
