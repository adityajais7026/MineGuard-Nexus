from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PROJECT_NAME: str = "MineGuard Nexus"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEMO_MODE: bool = False
    ENABLE_DEMO_SEED: bool = False
    ENABLE_DEMO_LOGIN_PANEL: bool = False
    ENABLE_API_DOCS: bool = True
    AUTH_RATE_LIMIT_MAX_REQUESTS: int = 40
    AUTH_RATE_LIMIT_WINDOW_SECONDS: int = 60
    TRUSTED_PROXY_IPS: str = "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
    TRUSTED_CLIENT_IP_HEADER: str = ""

    DATABASE_URL: str = ""
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_POOL_RECYCLE: int = 300

    JWT_SECRET_KEY: str = ""
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    FRONTEND_URL: str = "http://localhost:5173"
    ALLOWED_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    STORAGE_BACKEND: str = "local"
    LOCAL_STORAGE_PATH: str = "./storage"
    MAX_UPLOAD_SIZE_MB: int = 25

    AI_MODEL_PATH: str = "yolov8n.onnx"
    AI_PPE_MODEL_PATH: str = ""
    AI_PPE_CLASSES: str = ""
    AI_DEFAULT_REQUIRED_PPE: str = "helmet,vest"
    AI_MODEL_URL: str = ""
    AI_MODEL_SHA256: str = ""
    AI_MODEL_LICENSE: str = ""
    AI_CONFIDENCE_THRESHOLD: float = 0.35
    AI_DEDUP_WINDOW_SECONDS: int = 300

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if not value:
            return value
        v = value.strip()
        if v.startswith("postgres://"):
            v = "postgresql+psycopg://" + v[len("postgres://") :]
        elif v.startswith("postgresql://"):
            v = "postgresql+psycopg://" + v[len("postgresql://") :]
        return v

    @property
    def cors_origins(self) -> List[str]:
        origins = [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]
        if self.FRONTEND_URL and self.FRONTEND_URL not in origins:
            origins.append(self.FRONTEND_URL)
        return origins

    @property
    def storage_root(self) -> Path:
        p = Path(self.LOCAL_STORAGE_PATH)
        if not p.is_absolute():
            p = BASE_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache()
def get_settings() -> Settings:
    return Settings()
