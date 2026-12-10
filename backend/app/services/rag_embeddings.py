import math
import threading
from collections.abc import Callable, Sequence
from typing import Protocol

from app.core.config import Settings, get_settings

BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class EmbeddingBackendProtocol(Protocol):
    """Replaceable embedding backend for lazy model loading and unit testing."""

    @property
    def dimension(self) -> int: ...

    @property
    def device(self) -> str: ...

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...


def validate_and_normalize_vectors(
    vectors: Sequence[Sequence[float]], *, expected_dim: int
) -> list[list[float]]:
    """Validate finiteness, vector dimension, and unit L2 normalization."""
    normalized: list[list[float]] = []
    for index, raw_vec in enumerate(vectors):
        if len(raw_vec) != expected_dim:
            raise ValueError(
                f"Embedding at index {index} has dimension {len(raw_vec)}; expected {expected_dim}."
            )
        floats = [float(v) for v in raw_vec]
        if not all(math.isfinite(v) for v in floats):
            raise ValueError(f"Embedding at index {index} contains non-finite values.")
        norm = math.sqrt(sum(v * v for v in floats))
        if norm <= 1e-12:
            raise ValueError(f"Embedding at index {index} has zero L2 norm.")
        if abs(norm - 1.0) > 1e-4:
            floats = [v / norm for v in floats]
        normalized.append(floats)
    return normalized


class HuggingFaceEmbeddingBackend:
    """Lazy-loaded local Transformers backend for dense passage/query embeddings."""

    def __init__(self, settings: Settings) -> None:
        import torch
        from transformers import AutoModel, AutoTokenizer

        resolved_device = settings.rag_embedding_device.strip().lower()
        if resolved_device.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError(
                "RAG_EMBEDDING_DEVICE is set to CUDA, but CUDA is unavailable on this host."
            )

        load_kwargs: dict[str, object] = {
            "revision": settings.rag_embedding_model_revision,
            "local_files_only": settings.rag_embedding_local_files_only,
        }
        if settings.rag_embedding_cache_dir:
            load_kwargs["cache_dir"] = settings.rag_embedding_cache_dir

        self._torch = torch
        self._device = resolved_device
        self._max_length = settings.rag_embedding_max_length
        self._batch_size = settings.rag_embedding_batch_size
        self._tokenizer = AutoTokenizer.from_pretrained(
            settings.rag_embedding_model_id, **load_kwargs
        )
        self._model = AutoModel.from_pretrained(settings.rag_embedding_model_id, **load_kwargs)
        hidden_size = getattr(self._model.config, "hidden_size", None)
        if hidden_size != settings.rag_embedding_dimension:
            raise ValueError(
                f"Configured embedding dimension {settings.rag_embedding_dimension} does not match "
                f"model hidden_size {hidden_size}."
            )
        self._dimension = int(hidden_size)
        self._model.to(self._device)
        self._model.eval()

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def device(self) -> str:
        return self._device

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        all_vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            encoded = self._tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=self._max_length,
                return_tensors="pt",
            )
            encoded = {k: v.to(self._device) for k, v in encoded.items()}
            with self._torch.inference_mode():
                outputs = self._model(**encoded)
                # BGE models use normalized [CLS] pooling per 1_Pooling/config.json.
                cls_embeddings = outputs.last_hidden_state[:, 0]
                normalized = self._torch.nn.functional.normalize(cls_embeddings, p=2, dim=1)
                all_vectors.extend(normalized.detach().cpu().tolist())
        return all_vectors


class LocalEmbeddingService:
    """Lazy-loading embedding service with strict dimension and norm validation."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        backend_factory: Callable[[Settings], EmbeddingBackendProtocol] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._backend_factory = backend_factory or HuggingFaceEmbeddingBackend
        self._backend: EmbeddingBackendProtocol | None = None
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        """Return True once the embedding backend has been lazily initialized."""
        return self._backend is not None

    @property
    def model_id(self) -> str:
        return self._settings.rag_embedding_model_id

    @property
    def model_revision(self) -> str:
        return self._settings.rag_embedding_model_revision

    @property
    def dimension(self) -> int:
        return self._settings.rag_embedding_dimension

    def _get_backend(self) -> EmbeddingBackendProtocol:
        if self._backend is None:
            with self._lock:
                if self._backend is None:
                    backend = self._backend_factory(self._settings)
                    if backend.dimension != self._settings.rag_embedding_dimension:
                        raise ValueError(
                            f"Embedding backend dimension {backend.dimension} does not match "
                            f"configured dimension {self._settings.rag_embedding_dimension}."
                        )
                    self._backend = backend
        return self._backend

    def format_query_text(self, query: str) -> str:
        """Apply model-documented retrieval instruction for BGE query strings."""
        cleaned = query.strip()
        if not cleaned:
            raise ValueError("Search query text cannot be empty.")
        if "bge" in self._settings.rag_embedding_model_id.lower():
            return f"{BGE_QUERY_INSTRUCTION}{cleaned}"
        return cleaned

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed document passages locally and validate dimensionality and norms."""
        if not texts:
            return []
        backend = self._get_backend()
        raw_vectors = backend.embed_texts(texts)
        if len(raw_vectors) != len(texts):
            raise ValueError(
                f"Embedding backend returned {len(raw_vectors)} vectors for {len(texts)} passages."
            )
        return validate_and_normalize_vectors(
            raw_vectors, expected_dim=self._settings.rag_embedding_dimension
        )

    def embed_query(self, query: str) -> list[float]:
        """Embed one natural-language query locally and return its validated vector."""
        formatted = self.format_query_text(query)
        backend = self._get_backend()
        raw_vectors = backend.embed_texts([formatted])
        if len(raw_vectors) != 1:
            raise ValueError(f"Embedding backend returned {len(raw_vectors)} vectors for 1 query.")
        return validate_and_normalize_vectors(
            raw_vectors, expected_dim=self._settings.rag_embedding_dimension
        )[0]
