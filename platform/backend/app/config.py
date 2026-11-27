"""Settings loaded from environment variables / backend/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PLATFORM_DIR = BACKEND_DIR.parent
REPO_DIR = PLATFORM_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    secret_key: str = Field(min_length=32)
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'var' / 'app.db').as_posix()}"
    ai_engine_dir: Path = REPO_DIR / "ai_engine"
    raw_data_dir: Path | None = None
    frontend_dist: Path = PLATFORM_DIR / "frontend" / "dist"
    cors_origins: list[str] = ["http://localhost:5173"]
    cookie_secure: bool = False
    admin_username: str | None = None
    admin_password: str | None = None
    login_max_failures: int = 5
    login_window_minutes: int = 15
    auto_ingest: bool = True
    live_worker: bool = True  # background thread of the real-time feed (tests switch it off and call refresh())

    @property
    def raw_dir(self) -> Path:
        return self.raw_data_dir or self.ai_engine_dir / "data" / "raw"


@lru_cache
def get_settings() -> Settings:
    return Settings()
