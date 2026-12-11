import json
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings, get_settings

TModel = TypeVar("TModel", bound=BaseModel)


class LLMError(RuntimeError):
    """Base error for local LLM adapter failures."""


class LLMConnectionError(LLMError):
    """Raised when the local Ollama endpoint cannot be reached or returns 5xx."""


class LLMTimeoutError(LLMError):
    """Raised when a local Ollama request exceeds its configured timeout."""


class LLMModelUnavailableError(LLMError):
    """Raised when the configured model is not installed locally (never auto-pulled)."""


class LLMOutputValidationError(LLMError):
    """Raised when Ollama returns malformed or schema-invalid JSON."""


class OllamaModelInfo(BaseModel):
    """Metadata reported by Ollama `/api/tags` for one locally installed model."""

    name: str
    size_bytes: int | None = None
    digest: str | None = None
    parameter_size: str | None = None
    quantization_level: str | None = None
    family: str | None = None


class OllamaAvailability(BaseModel):
    """Runtime inspection summary of the local Ollama daemon and configured model."""

    reachable: bool
    base_url: str
    configured_model: str
    configured_model_installed: bool
    installed_models: list[OllamaModelInfo] = Field(default_factory=list)
    error: str | None = None


class LocalLLMClientProtocol(Protocol):
    """Replaceable local LLM protocol for orchestrator agents and unit tests."""

    @property
    def model_name(self) -> str: ...

    async def inspect_availability(self) -> OllamaAvailability: ...

    async def generate_structured(
        self,
        *,
        messages: list[dict[str, str]],
        schema_model: type[TModel],
        temperature: float = 0.0,
    ) -> tuple[TModel, dict[str, Any]]: ...


class OllamaClient:
    """Async HTTP client for local Ollama (`/api/tags` and `/api/chat`, no auto-pull)."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._base_url = self._settings.ollama_base_url.rstrip("/")
        self._model = self._settings.ollama_model
        self._timeout = float(self._settings.ollama_timeout_seconds)
        self._transport = transport

    @property
    def model_name(self) -> str:
        return self._model

    def _build_client(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "timeout": httpx.Timeout(self._timeout),
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def inspect_availability(self) -> OllamaAvailability:
        """Inspect locally installed Ollama models without downloading or pulling anything."""
        try:
            async with self._build_client() as client:
                response = await client.get("/api/tags")
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            return OllamaAvailability(
                reachable=False,
                base_url=self._base_url,
                configured_model=self._model,
                configured_model_installed=False,
                error=f"Ollama timeout after {self._timeout}s: {exc}",
            )
        except (httpx.HTTPError, ValueError) as exc:
            return OllamaAvailability(
                reachable=False,
                base_url=self._base_url,
                configured_model=self._model,
                configured_model_installed=False,
                error=f"{type(exc).__name__}: {exc}",
            )

        raw_models = payload.get("models") if isinstance(payload, dict) else None
        models: list[OllamaModelInfo] = []
        if isinstance(raw_models, list):
            for entry in raw_models:
                if not isinstance(entry, dict) or not entry.get("name"):
                    continue
                details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
                models.append(
                    OllamaModelInfo(
                        name=str(entry["name"]),
                        size_bytes=(
                            int(entry["size"]) if isinstance(entry.get("size"), int) else None
                        ),
                        digest=str(entry["digest"]) if entry.get("digest") else None,
                        parameter_size=(
                            str(details["parameter_size"])
                            if details.get("parameter_size")
                            else None
                        ),
                        quantization_level=(
                            str(details["quantization_level"])
                            if details.get("quantization_level")
                            else None
                        ),
                        family=str(details["family"]) if details.get("family") else None,
                    )
                )

        installed_names = {m.name for m in models}
        return OllamaAvailability(
            reachable=True,
            base_url=self._base_url,
            configured_model=self._model,
            configured_model_installed=self._model in installed_names,
            installed_models=models,
        )

    async def generate_structured(
        self,
        *,
        messages: list[dict[str, str]],
        schema_model: type[TModel],
        temperature: float = 0.0,
    ) -> tuple[TModel, dict[str, Any]]:
        """Invoke `/api/chat` with Pydantic JSON schema enforcement and strict validation."""
        availability = await self.inspect_availability()
        if not availability.reachable:
            raise LLMConnectionError(
                availability.error or f"Ollama daemon at {self._base_url} is unreachable."
            )
        if not availability.configured_model_installed:
            available_list = ", ".join(m.name for m in availability.installed_models) or "none"
            raise LLMModelUnavailableError(
                f"Configured Ollama model '{self._model}' is not installed locally "
                f"(installed: {available_list}). Automatic model pulling is disabled."
            )

        request_body = {
            "model": self._model,
            "messages": messages,
            "stream": False,
            "format": schema_model.model_json_schema(),
            "options": {
                "temperature": temperature,
                "seed": 42,
            },
        }

        try:
            async with self._build_client() as client:
                response = await client.post("/api/chat", json=request_body)
                if response.status_code == 404:
                    raise LLMModelUnavailableError(
                        f"Ollama model '{self._model}' returned HTTP 404 from /api/chat."
                    )
                response.raise_for_status()
                raw_payload = response.json()
        except LLMError:
            raise
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"Ollama /api/chat timed out after {self._timeout}s: {exc}"
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMConnectionError(f"Ollama HTTP error: {exc}") from exc

        if not isinstance(raw_payload, dict):
            raise LLMOutputValidationError("Ollama response payload is not a JSON object.")

        message = raw_payload.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMOutputValidationError("Ollama returned empty message content.")

        try:
            parsed_json = json.loads(content)
            validated = schema_model.model_validate(parsed_json)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise LLMOutputValidationError(
                f"Ollama output failed {schema_model.__name__} validation: {exc}"
            ) from exc

        metrics: dict[str, Any] = {
            "model": raw_payload.get("model", self._model),
            "total_duration_ns": raw_payload.get("total_duration"),
            "load_duration_ns": raw_payload.get("load_duration"),
            "prompt_eval_count": raw_payload.get("prompt_eval_count"),
            "eval_count": raw_payload.get("eval_count"),
            "eval_duration_ns": raw_payload.get("eval_duration"),
        }
        return validated, metrics
