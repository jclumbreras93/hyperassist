"""Configuración centralizada (12-factor): todo se lee de variables de entorno o de `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- Proveedor LLM -------------------------------------------------------
    # mistral | openai | ollama | fake (fake = sin red ni coste, para tests/CI/demo offline)
    llm_provider: str = "mistral"
    llm_api_key: str = ""
    llm_base_url: str = ""  # vacío = URL por defecto del proveedor
    chat_model: str = "mistral-small-latest"
    embedding_model: str = "mistral-embed"
    embedding_dim: int = 1024
    llm_timeout_s: float = 60.0
    llm_temperature: float = 0.1
    max_output_tokens: int = 700

    # --- Vector store --------------------------------------------------------
    # vacío = Qdrant en memoria (ideal para probar sin Docker)
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    collection: str = "hyperassist_docs"

    # --- RAG -----------------------------------------------------------------
    docs_dir: Path = ROOT_DIR / "data" / "docs"
    users_file: Path = ROOT_DIR / "data" / "users.yaml"
    prompts_dir: Path = ROOT_DIR / "prompts"
    prompt_version: str = "rag_answer_v2"
    chunk_size: int = 900
    chunk_overlap: int = 120
    top_k: int = 5
    prefetch_k: int = 20
    auto_ingest: bool = True  # indexa data/docs al arrancar si la colección está vacía

    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()
