from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "SkinSense AI"
    app_env: str = "development"
    database_url: str = "sqlite:///./skinsense.db"
    frontend_url: str = "http://localhost:3000"
    secret_key: str = "change-me-in-development"
    dev_mock_ai: bool = True
    store_scan_images: bool = False
    local_storage_path: Path = Path("storage/private")
    ai_model_path: Path | None = None
    ai_model_version: str = "unavailable"
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3-vl:4b"
    max_upload_bytes: int = 10 * 1024 * 1024

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()