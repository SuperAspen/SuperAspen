from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")
DATA_DIR = Path(os.getenv("SUPERASPEN_DATA_DIR", BACKEND_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
EXPORT_DIR = DATA_DIR / "exports"
BACKEND_DIR.joinpath("data").mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


class Settings:
    app_name: str = "SuperAspen"
    version: str = "0.1.0"
    jwt_secret: str = os.getenv("SUPERASPEN_JWT_SECRET", "dev-superaspen-change-me-in-production")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = int(os.getenv("SUPERASPEN_TOKEN_MINUTES", "10080"))
    database_url: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{(BACKEND_DIR / 'data' / 'superaspen.db').as_posix()}"
    )
    cors_origins: list[str] = [
        x.strip()
        for x in os.getenv(
            "SUPERASPEN_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if x.strip()
    ]
    llm_provider: str = os.getenv("LLM_PROVIDER", "local")
    asr_provider: str = os.getenv("ASR_PROVIDER", "local")
    tts_provider: str = os.getenv("TTS_PROVIDER", "local")
    storage_provider: str = os.getenv("STORAGE_PROVIDER", "local")
    dashscope_api_key: str = os.getenv("DASHSCOPE_API_KEY", "")
    oss_endpoint: str = os.getenv("OSS_ENDPOINT", "")
    oss_bucket: str = os.getenv("OSS_BUCKET", "")
    demo_email: str = os.getenv("SUPERASPEN_DEMO_EMAIL", "demo@superaspen.app")
    demo_password: str = os.getenv("SUPERASPEN_DEMO_PASSWORD", "SuperAspen2026!")

    @property
    def data_dir(self) -> Path:
        return DATA_DIR

    @property
    def upload_dir(self) -> Path:
        return UPLOAD_DIR

    @property
    def export_dir(self) -> Path:
        return EXPORT_DIR

    @property
    def provider(self) -> str:
        return self.llm_provider


settings = Settings()
