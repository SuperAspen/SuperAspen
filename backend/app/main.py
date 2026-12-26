from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .database import Base, SessionLocal, engine
from .routers import auth, growth, media, meetings, templates, voice
from .seeds import seed_demo, seed_templates


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    settings.export_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_templates(db)
        seed_demo(db, settings.demo_email, settings.demo_password)
    finally:
        db.close()
    yield


app = FastAPI(title="SuperAspen API", version="0.1.0", description="AI 会议表达训练场 — 三阶段开放规格实现", lifespan=lifespan)

raw_origins = settings.cors_origins
origins = [o for o in (raw_origins if isinstance(raw_origins, (list, tuple)) else str(raw_origins).split(",")) if str(o).strip()]
app.add_middleware(
    CORSMiddleware, allow_origins=origins or ["*"], allow_credentials=False,
    allow_methods=["*"], allow_headers=["*"], expose_headers=["Content-Disposition"],
)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail
    if isinstance(detail, dict):
        body = {"message": detail.get("message", "请求失败"), **detail}
    else:
        body = {"message": str(detail), "detail": detail}
    return JSONResponse(status_code=exc.status_code, content=body)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", []) if x != "body")
        errors.append({"field": loc, "message": e.get("msg", "参数不合法")})
    return JSONResponse(status_code=422, content={"message": "请求参数校验失败", "errors": errors})


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "superaspen", "version": "0.1.0", "provider": settings.provider, "ai_mode": "local" if settings.provider == "local" else settings.provider}


@app.get("/api/meta")
def meta():
    return {
        "name": "SuperAspen", "tagline": "在真实的会议里，练习更清晰的表达",
        "provider": settings.provider,
        "voice": {"asr": settings.asr_provider, "tts": settings.tts_provider, "clone": settings.voice_clone_provider,
                  "cloud_asr": settings.asr_provider == "dashscope" and bool(settings.dashscope_api_key),
                  "cloud_tts": settings.tts_provider == "dashscope" and bool(settings.dashscope_api_key),
                  "enabled": settings.voice_enabled},
        "notice": "默认本地模式：AI 陪练与复盘使用确定性本地规则，不调用外部大模型、不上传云端。",
    }


app.include_router(auth.router, prefix="/api")
app.include_router(templates.router, prefix="/api")
app.include_router(media.router, prefix="/api")
app.include_router(meetings.router, prefix="/api")
app.include_router(growth.router, prefix="/api")
app.include_router(voice.router, prefix="/api")
