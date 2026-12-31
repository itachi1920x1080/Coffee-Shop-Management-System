from pathlib import Path
from typing import Literal

from pydantic import ConfigDict
from pydantic_settings import BaseSettings


BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_LOCAL_DB_PATH = (BACKEND_DIR / "coffee_shop.db").as_posix()


class Settings(BaseSettings):
    PROJECT_NAME: str = "Coffee Shop API"
    DATABASE_URL: str
    LOCAL_DATABASE_URL: str = f"sqlite:///{DEFAULT_LOCAL_DB_PATH}"
    API_DATABASE_MODE: Literal["local", "postgres"] = "local"
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    PUBLIC_REGISTRATION_ENABLED: bool = False
    CORS_ORIGINS: str = ""
    GEMINI_API_KEY: str | None = None
    SYNC_INTERVAL_SECONDS: int = 15
    CLOUD_HEALTH_TIMEOUT_SECONDS: float = 3.0

    model_config = ConfigDict(env_file=".env", extra="ignore")


settings = Settings()
