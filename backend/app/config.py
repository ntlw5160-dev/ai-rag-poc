from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
_ENV_FILE = _BACKEND_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg2://rfp_user:change_me@10.11.11.13:5432/rfp_analysis"
    secret_key: str = "rfp-poc-secret-change-in-production"
    access_token_expire_minutes: int = 480
    upload_dir: str = "./storage/uploads"
    cors_origins: str = "http://10.11.11.13:8501,http://localhost:8501"
    ollama_base_url: str = "http://10.11.11.12:11434"
    ollama_model: str = "qwen3:8b"
    ollama_timeout_seconds: int = 300
    analysis_max_chars: int = 18000
    knowledge_chunk_size: int = 800
    knowledge_chunk_overlap: int = 100
    use_mock_llm: bool = False


settings = Settings()
