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
    asr_provider: str = os.getenv("ASR_PROVIDER", "whisper")
    tts_provider: str = os.getenv("TTS_PROVIDER", "sapi" if os.name == "nt" else "local")
    asr_model: str = os.getenv("ASR_MODEL", "base" if asr_provider == "whisper" else "qwen3-asr-flash-realtime")
    tts_model: str = os.getenv("TTS_MODEL", "cosyvoice-v3-flash")
    tts_sapi_voice: str = os.getenv("TTS_SAPI_VOICE", "")
    tts_sapi_rate: int = int(os.getenv("TTS_SAPI_RATE", "0"))
    voice_clone_provider: str = os.getenv("VOICE_CLONE_PROVIDER", os.getenv("TTS_PROVIDER", "local"))
    dashscope_ws_url: str = os.getenv("DASHSCOPE_ASR_WS_URL", "wss://dashscope.aliyuncs.com/api-ws/v1/realtime")
    dashscope_http_base: str = os.getenv("DASHSCOPE_HTTP_BASE", "https://dashscope.aliyuncs.com/api/v1")
    voice_ffmpeg_bin: str = os.getenv("FFMPEG_BIN", "ffmpeg")
    whisper_download_root: str = os.getenv("WHISPER_DOWNLOAD_ROOT", str(Path.home() / ".cache" / "whisper"))
    whisper_timeout: float = float(os.getenv("WHISPER_TIMEOUT", "180"))
    voice_max_capture_seconds: int = int(os.getenv("VOICE_MAX_CAPTURE_SECONDS", "120"))
    voice_max_capture_bytes: int = int(os.getenv("VOICE_MAX_CAPTURE_BYTES", str(10 * 1024 * 1024)))
    voice_sample_ttl_days: int = int(os.getenv("VOICE_SAMPLE_TTL_DAYS", "7"))
    voice_retention_days: int = int(os.getenv("VOICE_RETENTION_DAYS", "30"))
    voice_ticket_seconds: int = int(os.getenv("VOICE_TICKET_SECONDS", "60"))
    voice_single_worker: bool = os.getenv("VOICE_SINGLE_WORKER", "true").lower() not in ("0", "false", "no")
    voice_enabled: bool = os.getenv("VOICE_ENABLED", "true").lower() not in ("0", "false", "no")
    voice_broadcast_default: bool = os.getenv("VOICE_BROADCAST_DEFAULT", "true").lower() not in ("0", "false", "no")
    voice_auto_reply_default: bool = os.getenv("VOICE_AUTO_REPLY_DEFAULT", "true").lower() not in ("0", "false", "no")
    voice_broadcast_voice: str = os.getenv("VOICE_BROADCAST_VOICE", "longxiaochun")
    llm_recent_turns: int = int(os.getenv("LLM_RECENT_TURNS", "6"))
    llm_summary_max_chars: int = int(os.getenv("LLM_SUMMARY_MAX_CHARS", "900"))
    asr_region: str = os.getenv("DASHSCOPE_REGION", "beijing")
    tts_region: str = os.getenv("DASHSCOPE_REGION", "beijing")
    voice_provider_retries: int = int(os.getenv("VOICE_PROVIDER_RETRIES", "1"))
    voice_provider_timeout: float = float(os.getenv("VOICE_PROVIDER_TIMEOUT", "8"))
    voice_capture_idle_timeout: float = float(os.getenv("VOICE_CAPTURE_IDLE_TIMEOUT", "30"))
    testing: bool = os.getenv("SUPERASPEN_TESTING", "").lower() in ("1", "true", "yes")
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
    def voice_sample_dir(self) -> Path:
        return self.data_dir / "private" / "voice_samples"

    @property
    def speech_dir(self) -> Path:
        return self.data_dir / "private" / "speech"

    @property
    def tts_cache_dir(self) -> Path:
        return self.data_dir / "private" / "tts_cache"

    @property
    def provider(self) -> str:
        return self.llm_provider


settings = Settings()
