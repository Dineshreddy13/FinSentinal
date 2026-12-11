"""Local LLM integration package."""

from app.integrations.llm.ollama import (
    LLMConnectionError,
    LLMError,
    LLMModelUnavailableError,
    LLMOutputValidationError,
    LLMTimeoutError,
    LocalLLMClientProtocol,
    OllamaAvailability,
    OllamaClient,
    OllamaModelInfo,
)

__all__ = [
    "LLMConnectionError",
    "LLMError",
    "LLMModelUnavailableError",
    "LLMOutputValidationError",
    "LLMTimeoutError",
    "LocalLLMClientProtocol",
    "OllamaAvailability",
    "OllamaClient",
    "OllamaModelInfo",
]
