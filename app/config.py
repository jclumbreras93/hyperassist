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
    prompt_version: str = "rag_answer_v3"
    chunk_size: int = 900
    chunk_overlap: int = 120
    top_k: int = 5
    prefetch_k: int = 20
    # Exposición pública (ver app/guard.py). 0 = sin límite, que es lo cómodo en local.
    access_code: str = ""   # si se define, todo salvo /health exige la cabecera X-Access-Code
    public_demo: bool = False
    daily_budget_usd: float = 0.0
    rate_limit_per_minute: int = 0
    max_upload_mb: int = 10
    auto_ingest: bool = True  # indexa data/docs al arrancar si la colección está vacía

    # --- Base de datos y agente --------------------------------------------
    # SQLite por defecto; en Docker: postgresql+psycopg://usuario:clave@postgres:5432/hyperassist
    database_url: str = ""
    catalog_file: Path = ROOT_DIR / "data" / "catalog" / "precios_2026.yaml"
    agent_prompt_version: str = "agente_presupuestos_v6"
    agent_max_steps: int = 10

    # --- Automatización documental --------------------------------------------
    purchases_file: Path = ROOT_DIR / "data" / "catalog" / "compras_ejemplo.yaml"
    extraction_prompt_version: str = "extraccion_documentos_v2"
    ocr_enabled: bool = False  # PDFs escaneados con Mistral OCR (4 $ / 1.000 páginas)

    # --- LLMOps ----------------------------------------------------------------
    small_model: str = "ministral-8b-latest"  # vacío = router desactivado
    judge_model: str = "mistral-large-latest"  # el juez debe ser más capaz que el modelo evaluado
    cache_enabled: bool = True
    cache_threshold: float = 0.95
    cache_ttl_hours: int = 24 * 7

    # --- Privacidad y cumplimiento (fase 5) ----------------------------------------
    pii_policy: str = "mask"  # mask: seudonimizar antes del LLM | block: rechazar | off: sin control
    retention_days_metrics: int = 365    # llm_requests
    retention_days_audit: int = 730      # auditoria (2 años)
    responsable_contacto: str = "privacidad@instalaciones-tajo.example"

    log_level: str = "INFO"


    @property
    def resolved_database_url(self) -> str:
        return self.database_url or f"sqlite:///{ROOT_DIR / 'hyperassist.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
