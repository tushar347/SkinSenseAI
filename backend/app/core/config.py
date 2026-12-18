from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# The shipped default. Starting outside development with this value would sign
# every JWT with a publicly known constant.
DEFAULT_SECRET_KEY = "change-me-in-development"
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    app_name: str = "SkinSense AI"
    app_env: str = "development"
    database_url: str = "sqlite:///./skinsense.db"
    frontend_url: str = "http://localhost:3000"
    secret_key: str = DEFAULT_SECRET_KEY
    dev_mock_ai: bool = True
    store_scan_images: bool = False
    local_storage_path: Path = Path("storage/private")
    ai_model_path: Path | None = None
    ai_model_version: str = "unavailable"
    ollama_enabled: bool = False
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3-vl:4b"
    max_upload_bytes: int = 10 * 1024 * 1024
    # Optional override for the development-only seed accounts. Empty means the
    # shipped sample constant in backend/app/db/seed.py is used.
    dev_seed_password: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"

    def validate_runtime(self) -> None:
        """Refuse to run with insecure defaults outside development.

        Raises RuntimeError so the process fails fast at startup rather than
        silently signing tokens with a public constant.
        """
        if self.is_development:
            return
        problems: list[str] = []
        if self.secret_key == DEFAULT_SECRET_KEY:
            problems.append("SECRET_KEY is still the shipped default")
        elif len(self.secret_key) < MIN_SECRET_KEY_LENGTH:
            problems.append(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters")
        if self.dev_mock_ai:
            problems.append("DEV_MOCK_AI must be false outside development")
        if problems:
            raise RuntimeError(
                "Refusing to start with insecure configuration: " + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()