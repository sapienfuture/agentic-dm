"""Application configuration using pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `model_dm` etc. are settings, not pydantic internals.
        protected_namespaces=("settings_",),
    )

    # Paths
    base_dir: Path = Path(__file__).parent.parent.parent
    data_dir: Path = base_dir / "data"
    pdf_dir: Path = data_dir / "pdfs"
    transcript_dir: Path = data_dir / "transcripts"
    audio_dir: Path = data_dir / "audio"
    #: Portraits and maps, keyed by content hash. Gitignored with the rest of `data/`.
    asset_dir: Path = data_dir / "assets"
    canon_dir: Path = data_dir / "canon"
    # Harvested D&D Beyond markdown; gitignored: the text is copyrighted, never commit it.
    ddb_dir: Path = data_dir / "ddb"

    # Claude, through backend/model/. `subscription` is the Agent SDK signed in with
    # the user's own plan; `api_key` is the Messages API; `fake` is for tests and CI.
    model_auth: Literal["subscription", "api_key", "fake"] = "subscription"
    anthropic_api_key: str = ""
    model_dm: str = "claude-sonnet-5-5"
    model_helper: str = "claude-haiku-5-5"

    # OpenAI: portraits and page vision only; every text call is Claude's.
    openai_api_key: str = ""
    openai_image_model: str = "gpt-image-1"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_vision_model: str = "gpt-4o"
    embedding_dimensions: int = 1536

    local_embedding_model: str = "BAAI/bge-small-en-v1.5"  # MIT, 384 dims, ~70 MB, CPU
    local_embedding_dimensions: int = 384
    local_embedding_cache_dir: Path = data_dir / "models"
    #: Section vectors kept between runs (CachedEmbedder); CI sets it. Unset: none.
    embedding_vector_cache_dir: Path | None = None
    #: Off means names and word search only, exactly as before embeddings.
    embeddings_enabled: bool = True

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "testpassword"


    # RAG
    retrieval_top_k: int = 5
    #: Local cross-encoder over the top passages; see CanonRetriever._reranked.
    rerank_enabled: bool = True
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    rerank_depth: int = 5
    rerank_chars: int = 600

    # Deepgram
    deepgram_api_key: str = ""

    # Speech: `local` needs the `speech` extra; `fake` is for tests and CI.
    speech_engine: Literal["local", "fake"] = "fake"
    speech_local_model: str = "base"
    speech_keep_audio: bool = False

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8001
    debug: bool = False

    #: Who may read the graph: `"alice:<sha256>,bob:<sha256>"`, hashed, one per person
    #: (see `backend/api/auth.py`). Empty means open, for local work; `main` warns loudly.
    access_tokens: str = ""

    #: Browser origins, comma-separated. Empty means any (local work); deploys set one.
    allowed_origins: str = ""


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()
