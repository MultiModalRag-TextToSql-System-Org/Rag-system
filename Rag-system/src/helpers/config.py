from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List, Optional
from pathlib import Path


class Settings(BaseSettings):

    APP_NAME: str
    APP_VERSION: str

    FILE_ALLOWED_TYPES: list
    FILE_MAX_SIZE: int
    FILE_DEFAULT_CHUNK_SIZE: int

    POSTGRES_USERNAME: str
    POSTGRES_PASSWORD: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int
    POSTGRES_MAIN_DATABASE: str

    # ======================= LLM =======================
    # ملاحظة: BaseSettings بيعمل validation للـ default كمان،
    # فأي حقل default بتاعه None لازم يكون Optional.

    GENERATION_BACKEND: str
    EMBEDDING_BACKEND: str

    OPENAI_API_KEY: Optional[str] = None
    OPENAI_API_URL: Optional[str] = None
    COHERE_API_KEY: Optional[str] = None
    HUGGINGFACE_API_KEY: Optional[str] = None
    HUGGINGFACE_EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    HUGGINGFACE_EMBEDDING_SIZE: int = 768
    GENERATION_TIMEOUT: float = 60.0

    GENERATION_MODEL_ID_LITERAL: Optional[List[str]] = None
    GENERATION_MODEL_ID: Optional[str] = None
    EMBEDDING_MODEL_ID: Optional[str] = None
    EMBEDDING_MODEL_SIZE: Optional[int] = None
    INPUT_DEFAULT_MAX_CHARACTERS: Optional[int] = None
    GENERATION_DEFAULT_MAX_TOKENS: Optional[int] = None
    GENERATION_DEFAULT_TEMPERATURE: Optional[float] = None

    # ======================= Vector DB =======================

    VECTOR_DB_BACKEND_LITERAL: Optional[List[str]] = None
    VECTOR_DB_BACKEND: str
    VECTOR_DB_PATH: str
    VECTOR_DB_DISTANCE_METHOD: Optional[str] = None
    VECTOR_DB_PGVEC_INDEX_THRESHLOD: int = 100

    PRIMARY_LANG: str = "en"
    DEFAULT_LANG: str = "en"

    # ======================= VLM =======================

    VLM_BACKEND: Optional[str] = None
    VLM_MODEL_ID: Optional[str] = None
    VLM_DEFAULT_MAX_OUTPUT_TOKENS: int = 600
    VLM_DEFAULT_TEMPERATURE: float = 0.1

    # Ollama (only used when VLM_BACKEND="OLLAMA")
    OLLAMA_API_KEY: Optional[str] = None
    OLLAMA_API_URL: Optional[str] = None
    OLLAMA_NUM_CTX: int = 2048

    # ======================= OCR =======================

    OCR_BACKEND: str = "paddleocr"
    OCR_LANGS: List[str] = ["ar", "en"]

    # ======================= Reranker =======================

    RERANKER_PROVIDER: str = "cohere"
    RERANKER_MODEL_ID: str = "rerank-v5.0-fast"
    RERANK_ENABLED: bool = True
    FINAL_CONTEXTS: int = 5
    NEIGHBOR_WINDOW: int = 2
    NEIGHBOR_MIN_RERANK: float = 0.5

    # ======================= SQL =======================

    SQL_PROVIDER: str = "sqlite"
    SQL_DATABASE_URL: str
    SQL_MAX_ROWS: int = 100
    SQL_MAX_RETRIES: int = 2
    SQL_ALLOW_CLIENT_DATABASE_URL: bool = False
    SQL_SEMANTIC_VERIFY: bool = False
    SQL_SCHEMA_CACHE_TTL: int = 300
    EXCEL_MAX_ROWS_PER_SHEET: int = 100000
    EXCEL_SQL_DIR: str = "assets/database/excel"
    CONNECTIONS_DB_PATH: str = "assets/database/connections.db"
    CONNECTIONS_SECRET_KEY: Optional[str] = None
    CONNECTIONS_ALLOW_PRIVATE_HOSTS: bool = False
    CONNECTIONS_MAX_PER_PROJECT: int = 10
    SQLITE_CONNECT_DIR: str = "assets/database/sql"
    SQLITE_UPLOAD_MAX_MB: int = 50

    # ======================= VIDEO =======================

    VIDEO_PROVIDER: str = "youtube"

    VIDEO_DEFAULT_CHUNK_SIZE: int = 1200
    VIDEO_DEFAULT_CHUNK_OVERLAP: int = 200

    VIDEO_DEFAULT_RETRIEVAL_LIMIT: int = 10
    VIDEO_DEFAULT_GENERATION_MAX_TOKENS: int = 2000
    VIDEO_DEFAULT_GENERATION_TEMPERATURE: float = 0.1

    # ======================= Langfuse =======================

    LANGFUSE_SECRET_KEY: str
    LANGFUSE_PUBLIC_KEY: str
    LANGFUSE_BASE_URL: str

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def get_settings():
    return Settings()