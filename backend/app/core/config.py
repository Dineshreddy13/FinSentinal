from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "FinSentinel"
    app_env: str = "development"
    log_level: str = "INFO"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    database_url: str = (
        "postgresql+psycopg://finsentinel:change_me_local_dev@localhost:5432/finsentinel"
    )

    # External data-provider endpoints (free / no API keys)
    nse_mcp_bhavcopy_url: str = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
    nse_mcp_cmmkt_url: str = "https://mcp.nseindia.in/cmmkt/mcp"
    gdelt_doc_api_url: str = "https://api.gdeltproject.org/api/v2/doc/doc"
    gdelt_gkg_lastupdate_url: str = "https://data.gdeltproject.org/gdeltv2/lastupdate.txt"
    alpha_vantage_base_url: str = "https://www.alphavantage.co/query"
    alpha_vantage_api_key: SecretStr | None = None
    alpha_vantage_min_interval_seconds: float = Field(default=12.5, ge=0)

    # Shared provider resilience controls
    provider_timeout_seconds: float = Field(default=20.0, gt=0)
    provider_mcp_read_timeout_seconds: float = Field(default=30.0, gt=0)
    provider_max_concurrency: int = Field(default=2, ge=1, le=10)
    provider_max_retries: int = Field(default=3, ge=0, le=10)
    provider_retry_base_delay_seconds: float = Field(default=1.0, gt=0)
    nse_mcp_min_interval_seconds: float = Field(default=0.5, ge=0)
    gdelt_min_interval_seconds: float = Field(default=5.5, ge=0)
    gdelt_gkg_timeout_seconds: float = Field(default=30.0, gt=0)
    gdelt_gkg_max_download_bytes: int = Field(default=50_000_000, ge=1024)
    gdelt_gkg_max_uncompressed_bytes: int = Field(default=250_000_000, ge=1024)
    gdelt_gkg_max_records: int = Field(default=200, ge=1, le=50000)
    rss_min_interval_seconds: float = Field(default=1.0, ge=0)
    rss_max_download_bytes: int = Field(default=10_000_000, ge=1024)
    provider_user_agent: str = "FinSentinel/0.1 (academic-research)"

    # FinBERT local inference configuration (no paid APIs, inference only)
    finbert_model_id: str = "ProsusAI/finbert"
    finbert_model_revision: str = "0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031"
    finbert_model_license: str = "CC BY-NC-SA 4.0"
    finbert_device: str = "cpu"
    finbert_local_files_only: bool = False
    finbert_cache_dir: str | None = None
    finbert_max_length: int = Field(default=512, ge=32, le=512)
    finbert_batch_size: int = Field(default=16, ge=1, le=128)
    finbert_inference_version: str = "1.1.0"

    # Quantitative Portfolio Risk Engine defaults
    risk_free_rate_annual: float = Field(default=0.06, ge=0.0, le=1.0)
    risk_var_confidence_level: float = Field(default=0.95, gt=0.5, lt=1.0)

    # RAG Financial Research Engine (local embeddings + pgvector hybrid retrieval)
    rag_embedding_model_id: str = "BAAI/bge-small-en-v1.5"
    rag_embedding_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    rag_embedding_model_license: str = "MIT"
    rag_embedding_dimension: int = Field(default=384, ge=64, le=4096)
    rag_embedding_device: str = "cpu"
    rag_embedding_local_files_only: bool = False
    rag_embedding_cache_dir: str | None = None
    rag_embedding_max_length: int = Field(default=512, ge=64, le=512)
    rag_embedding_batch_size: int = Field(default=16, ge=1, le=128)
    rag_chunk_size_chars: int = Field(default=900, ge=120, le=4000)
    rag_chunk_overlap_chars: int = Field(default=150, ge=0, le=1000)
    rag_pipeline_version: str = "1.0.0"

    # Local Ollama & Multi-Agent Orchestration (no paid APIs, no auto-pull)
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5-coder:3b"
    ollama_timeout_seconds: float = Field(default=60.0, ge=1.0, le=300.0)
    assistant_max_concurrency: int = Field(default=3, ge=1, le=8)
    assistant_agent_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    assistant_orchestrator_version: str = "1.0.0"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
