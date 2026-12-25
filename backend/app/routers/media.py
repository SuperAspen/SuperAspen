from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import MediaAsset, User

router = APIRouter(prefix="/media", tags=["media"])

MAX_IMAGE = 5 * 1024 * 1024
MAX_AUDIO = 15 * 1024 * 1024
EXT_BY_MIME = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif",
    "audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/wav": ".wav", "audio/x-wav": ".wav",
}


def media_out(m: MediaAsset) -> dict:
    return {"id": m.id, "filename": m.filename, "mime": m.mime, "kind": m.kind, "size": m.size, "url": m.url, "duration_ms": m.duration_ms, "created_at": m.created_at.isoformat()}


@router.post("/upload")
async def upload_media(file: UploadFile = File(...), kind: str = Form("image"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    mime = (file.content_type or "application/octet-stream").lower()
    ext = EXT_BY_MIME.get(mime)
    if kind == "image" and not (ext and mime.startswith("image/")):
        raise HTTPException(415, "仅支持 PNG、JPG、WebP、GIF 头像图片")
    if kind == "audio" and not (ext and mime.startswith("audio/")):
        raise HTTPException(415, "仅支持 WebM、OGG、MP3、M4A、WAV 音频")
    data = await file.read()
    limit = MAX_IMAGE if kind == "image" else MAX_AUDIO
    if len(data) > limit:
        raise HTTPException(413, f"文件过大，最大允许 {limit // (1024 * 1024)}MB")
    if len(data) == 0:
        raise HTTPException(400, "文件为空")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    storage_key = f"{uuid.uuid4().hex}{ext}"
    (Path(settings.upload_dir) / storage_key).write_bytes(data)
    m = MediaAsset(owner_id=user.id, filename=(file.filename or "file")[:200], mime=mime, kind=kind, size=len(data), storage_key=storage_key, url="")
    db.add(m)
    db.flush()
    m.url = f"/api/media/{m.id}/file"
    db.commit()
    db.refresh(m)
    return media_out(m)


@router.get("/{mid}/file")
def get_media_file(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = db.get(MediaAsset, mid)
    # Personal media is private: do not reveal existence to other accounts.
    if not m or m.deleted_at or m.owner_id != user.id:
        raise HTTPException(404, "素材不存在")
    path = Path(settings.upload_dir) / m.storage_key
    if not path.exists():
        raise HTTPException(404, "素材文件不存在")
    return FileResponse(path, media_type=m.mime)


@router.get("/{mid}")
def get_media(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = db.get(MediaAsset, mid)
    if not m or m.deleted_at or m.owner_id != user.id:
        raise HTTPException(404, "素材不存在")
    return media_out(m)


@router.delete("/{mid}")
def delete_media(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = db.get(MediaAsset, mid)
    if not m or m.deleted_at:
        raise HTTPException(404, "素材不存在")
    if m.owner_id != user.id:
        raise HTTPException(403, "无权删除该素材")
    m.deleted_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    path = Path(settings.upload_dir) / m.storage_key
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass
    db.commit()
    return {"deleted": True}
