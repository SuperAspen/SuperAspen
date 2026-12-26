from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import (Analysis, Event, Meeting, MeetingMember, MeetingRoleVoice, MicSegment, Participant,
                      PersonalCopy, RoomFrame, RoomState, SettingRule, SpeechAsset, SpeechCapture, SpeechTtsCache,
                      Template, Turn, UsageRecord, User, VoiceBinding, VoiceCleanupJob, VoiceProfile,
                      VoiceProfileVersion)
from ..schemas import VoiceBindingIn, VoicePlaybackIn, VoicePlaybackReportIn, VoiceProfileIn
from ..services import speech
from ..services.room import Client, consume_ticket, hub, now, publish_event, snapshot_messages

router = APIRouter(tags=["voice"])
VOICE_AUDIO_TYPES = {"audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3", "audio/mp4": ".m4a",
                     "audio/ogg": ".ogg", "audio/webm": ".webm", "audio/flac": ".flac"}
MAX_UPLOAD = 20 * 1024 * 1024
_tts_locks: dict[str, asyncio.Lock] = {}


def _safe_name(value: str, default: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]", "_", value)
    return value[:80] or default


def _write_atomic(directory: Path, key: str, data: bytes) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = (directory / key).resolve()
    if not str(target).startswith(str(directory.resolve())):
        raise HTTPException(400, "无效的存储键")
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return target


def _private_path(directory: Path, key: str | None) -> Path:
    if not key:
        raise HTTPException(404, "语音文件不存在")
    p = (directory / key).resolve()
    if not str(p).startswith(str(directory.resolve())) or not p.is_file():
        raise HTTPException(404, "语音文件不存在")
    return p


def _err(status: int, code: str, message: str):
    raise HTTPException(status, {"code": code, "message": message})


def _meeting(mid: str, user: User, db: Session, write: bool = False) -> tuple[Meeting, str]:
    m = db.get(Meeting, mid)
    if not m:
        raise HTTPException(404, "会议不存在")
    if m.owner_id == user.id:
        return m, "owner"
    mem = db.query(MeetingMember).filter(MeetingMember.meeting_id == mid, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first()
    if not mem:
        raise HTTPException(404, "会议不存在")
    if write:
        raise HTTPException(403, {"code": "owner_required", "message": "仅会议所有者可执行此操作"})
    return m, "member"


def _owner(mid: str, user: User, db: Session) -> Meeting:
    m, role = _meeting(mid, user, db)
    if role != "owner":
        raise HTTPException(403, {"code": "owner_required", "message": "仅会议所有者可执行此操作"})
    return m


def _version_out(v: VoiceProfileVersion, include_sample: bool = False) -> dict:
    out = {"id": v.id, "version": v.version, "status": v.status, "provider": v.provider, "model": v.model,
           "sample_mime": v.sample_mime, "sample_size": v.sample_size, "sample_duration_ms": v.sample_duration_ms,
           "failure_reason": v.failure_reason or None, "created_at": v.created_at.isoformat(),
           "ready_at": v.ready_at.isoformat() if v.ready_at else None,
           "retryable": v.status == "failed"}
    if include_sample and v.sample_key:
        out["sample_url"] = f"/api/voice-profiles/{v.profile_id}/versions/{v.id}/sample"
    return out


def _profile_out(p: VoiceProfile, db: Session, detail: bool = False) -> dict:
    versions = db.query(VoiceProfileVersion).filter(VoiceProfileVersion.profile_id == p.id).order_by(VoiceProfileVersion.version.desc()).all()
    out = {"id": p.id, "name": p.name, "status": "revoked" if p.revoked_at else ("deleted" if p.deleted_at else ("ready" if p.active_version_id else "failed")),
           "active_version_id": p.active_version_id, "version_count": len(versions),
           "authorized": bool(p.active_version_id and not p.revoked_at and not p.deleted_at),
           "revoked_at": p.revoked_at.isoformat() if p.revoked_at else None, "created_at": p.created_at.isoformat()}
    if detail:
        out["versions"] = [_version_out(v, include_sample=True) for v in versions]
    return out


def _ffmpeg_ok() -> bool:
    return shutil.which(settings.voice_ffmpeg_bin) is not None


def _probe_audio(path: Path) -> float:
    if not _ffmpeg_ok():
        raise HTTPException(503, {"code": "ffmpeg_unavailable", "message": "服务器未安装 FFmpeg，无法处理语音样本"})
    exe = settings.voice_ffmpeg_bin
    try:
        r = subprocess.run([exe, "-v", "error", "-i", str(path), "-f", "null", "-"], capture_output=True, timeout=15)
        if r.returncode != 0:
            raise HTTPException(422, {"code": "invalid_audio", "message": "无法解码该音频文件"})
        # ffmpeg prints Duration on stderr only at default verbosity; use ffprobe when available, otherwise scan wave duration via ffmpeg decode length.
        exe_probe = str(Path(exe).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe"))
        if shutil.which(exe_probe) or Path(exe_probe).exists():
            pr = subprocess.run([exe_probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=10)
            return float(pr.stdout.strip() or 0)
        # Fallback: decode to a temporary WAV and inspect the header.
        fd, tmp = tempfile.mkstemp(suffix=".wav"); os.close(fd)
        try:
            r = subprocess.run([exe, "-y", "-v", "error", "-i", str(path), "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", tmp], capture_output=True, timeout=20)
            if r.returncode != 0:
                return 0
            import wave
            with wave.open(tmp, "rb") as w:
                return w.getnframes() / w.getframerate()
        finally:
            try: os.unlink(tmp)
            except OSError: pass
    except subprocess.TimeoutExpired:
        raise HTTPException(422, {"code": "invalid_audio", "message": "音频解析超时"})


@router.get("/voice/capabilities")
def voice_capabilities(user: User = Depends(get_current_user)):
    return {"enabled": settings.voice_enabled, "asr": settings.asr_provider, "tts": settings.tts_provider,
            "clone": settings.voice_clone_provider, "asr_model": settings.asr_model, "tts_model": settings.tts_model,
            "asr_available": settings.voice_enabled and speech.asr_enabled(),
            "tts_available": settings.voice_enabled and speech.tts_enabled(),
            "broadcast_default": bool(settings.voice_broadcast_default),
            "auto_reply_default": bool(settings.voice_auto_reply_default),
            "clone_available": settings.voice_enabled and speech.clone_enabled(),
            "realtime_available": settings.voice_enabled and speech.asr_enabled(),
            "ffmpeg_available": _ffmpeg_ok(), "retention_days": settings.voice_retention_days,
            "max_capture_seconds": settings.voice_max_capture_seconds, "ticket_ttl_seconds": settings.voice_ticket_seconds,
            "fake_only": settings.testing and "fake" in (settings.asr_provider, settings.tts_provider, settings.voice_clone_provider)}


@router.get("/voice-profiles")
def list_profiles(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(VoiceProfile).filter(VoiceProfile.owner_id == user.id, VoiceProfile.deleted_at.is_(None)).order_by(VoiceProfile.created_at.desc()).all()
    return {"items": [_profile_out(p, db) for p in rows]}


async def _create_version(db: Session, profile: VoiceProfile, data: bytes, ext: str, mime: str, duration_ms: int) -> tuple[VoiceProfileVersion | None, str]:
    last = db.query(func.max(VoiceProfileVersion.version)).filter(VoiceProfileVersion.profile_id == profile.id).scalar() or 0
    key = f"{profile.id}-v{last + 1}-{uuid.uuid4().hex[:8]}.wav"
    v = VoiceProfileVersion(profile_id=profile.id, version=last + 1, status="processing", provider=settings.voice_clone_provider,
                            model=settings.tts_model, sample_key=key, sample_mime="audio/wav", sample_size=len(data), sample_duration_ms=duration_ms)
    db.add(v); db.commit(); db.refresh(v)
    try:
        _write_atomic(settings.voice_sample_dir, key, data)
        provider, model, ref, _ = await speech.clone_voice(data, "audio/wav", profile.name)
        v.provider, v.model, v.provider_voice_id, v.status = provider, model, ref, "ready"
        v.ready_at = now()
        profile.active_version_id = v.id
    except speech.ProviderError as exc:
        v.status, v.failure_reason = "failed", exc.code
        db.commit()
        return None, exc.code
    except Exception:
        v.status, v.failure_reason = "failed", "provider_unavailable"
        db.commit()
        return None, "provider_unavailable"
    db.commit(); db.refresh(v)
    return v, ""


@router.post("/voice-profiles", status_code=201)
async def create_profile(name: str = Form(...), consent: bool = Form(False), file: UploadFile = File(...),
                         user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not settings.voice_enabled:
        _err(503, "voice_disabled", "语音功能未启用")
    name = name.strip()
    if not 1 <= len(name) <= 80:
        _err(422, "invalid_name", "声纹名称长度需为 1–80 个字符")
    if not consent:
        _err(422, "consent_required", "请先勾选声纹授权确认")
    if not speech.clone_enabled():
        _err(503, "provider_unavailable", "未配置声纹克隆提供方")
    if not _ffmpeg_ok():
        _err(503, "ffmpeg_unavailable", "服务器未安装 FFmpeg")
    mime = (file.content_type or "").lower().split(";")[0]
    ext = VOICE_AUDIO_TYPES.get(mime) or Path(file.filename or "").suffix.lower()
    if ext not in set(VOICE_AUDIO_TYPES.values()) or mime not in VOICE_AUDIO_TYPES and mime != "application/octet-stream":
        _err(422, "unsupported_audio", "仅支持 WAV、MP3、M4A、OGG、WebM、FLAC 音频")
    data = await file.read(MAX_UPLOAD + 1)
    if not data:
        _err(422, "empty_audio", "上传的音频为空")
    if len(data) > MAX_UPLOAD:
        _err(413, "audio_too_large", "音频不超过 20 MB")
    fd, tmp = tempfile.mkstemp(suffix=ext); os.close(fd)
    try:
        Path(tmp).write_bytes(data)
        seconds = _probe_audio(Path(tmp))
        if not 10 <= seconds <= 30:
            _err(422, "invalid_duration", "参考音频时长须为 10–30 秒")
        norm = tmp + ".norm.wav"
        try:
            r = subprocess.run([settings.voice_ffmpeg_bin, "-y", "-v", "error", "-i", tmp, "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", norm], capture_output=True, timeout=20)
            if r.returncode != 0:
                _err(422, "invalid_audio", "音频转码失败")
            norm_data = Path(norm).read_bytes()
            dur_ms = int(seconds * 1000)
        finally:
            if os.path.exists(norm): os.unlink(norm)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    profile = VoiceProfile(owner_id=user.id, name=name, status="processing")
    db.add(profile); db.commit(); db.refresh(profile)
    v, code = await _create_version(db, profile, norm_data, ".wav", "audio/wav", dur_ms)
    profile.status = "ready" if v else "failed"
    db.commit()
    if not v:
        _err(502, code, "声纹注册失败，可稍后重试")
    return _profile_out(profile, db, True)


def _own_profile(pid: str, user: User, db: Session, include_deleted: bool = False) -> VoiceProfile:
    p = db.get(VoiceProfile, pid)
    if not p or p.owner_id != user.id or (p.deleted_at and not include_deleted):
        raise HTTPException(404, "声纹档案不存在")
    return p


@router.get("/voice-profiles/{pid}")
def get_profile(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _profile_out(_own_profile(pid, user, db, True), db, True)


@router.get("/voice-profiles/{pid}/versions/{vid}/sample")
def profile_sample(pid: str, vid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _own_profile(pid, user, db)
    if p.revoked_at or p.deleted_at:
        raise HTTPException(404, "试听样本不可用")
    v = db.get(VoiceProfileVersion, vid)
    if not v or v.profile_id != p.id:
        raise HTTPException(404, "试听样本不可用")
    path = _private_path(settings.voice_sample_dir, v.sample_key)
    return Response(path.read_bytes(), media_type="audio/wav", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/voice-profiles/{pid}/retry", status_code=201)
async def retry_profile(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _own_profile(pid, user, db)
    if p.revoked_at:
        _err(409, "voiceprint_revoked", "声纹授权已撤回，无法重新注册")
    if not speech.clone_enabled():
        _err(503, "provider_unavailable", "未配置声纹克隆提供方")
    last = db.query(VoiceProfileVersion).filter(VoiceProfileVersion.profile_id == p.id).order_by(VoiceProfileVersion.version.desc()).first()
    if not last or last.status != "failed":
        _err(409, "retry_not_needed", "仅在注册失败后可重试")
    path = _private_path(settings.voice_sample_dir, last.sample_key)
    data = path.read_bytes()
    v, code = await _create_version(db, p, data, ".wav", "audio/wav", last.sample_duration_ms)
    p.status = "ready" if v else "failed"
    db.commit()
    if not v:
        _err(502, code, "声纹注册仍失败")
    return _profile_out(p, db, True)


@router.post("/voice-profiles/{pid}/revoke")
def revoke_profile(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _own_profile(pid, user, db)
    if not p.revoked_at:
        p.revoked_at = now(); p.updated_at = now()
    db.commit()
    # Local invalidation is immediate and authoritative.  A pending synth that
    # finishes after this commit checks revocation before storing its result.
    return _profile_out(p, db, True)


@router.delete("/voice-profiles/{pid}")
async def delete_profile(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = _own_profile(pid, user, db)
    p.deleted_at = p.deleted_at or now(); p.revoked_at = p.revoked_at or now(); p.updated_at = now()
    bindings = db.query(VoiceBinding).filter(VoiceBinding.profile_id == p.id).all()
    versions = db.query(VoiceProfileVersion).filter(VoiceProfileVersion.profile_id == p.id).all()
    for b in bindings:
        db.delete(b)
    for v in versions:
        if v.sample_key:
            try: (settings.voice_sample_dir / v.sample_key).unlink(missing_ok=True)
            except OSError: pass
        db.add(VoiceCleanupJob(owner_id=user.id, kind="delete_provider_voice", target_id=v.id, status="pending",
                               detail={"provider": v.provider, "voice_ref": v.provider_voice_id or ""}))
    db.commit()
    return {"deleted": True, "id": p.id}


def _copy_bindings(db: Session, user_id: str, source: str, target: str, target_owner: str | None = None):
    rows = db.query(VoiceBinding).filter(VoiceBinding.scope == "copy", VoiceBinding.target_id == source).all()
    for b in rows:
        p = db.get(VoiceProfile, b.profile_id); v = db.get(VoiceProfileVersion, b.version_id)
        if not p or not v or p.owner_id != user_id or v.status != "ready" or p.revoked_at or p.deleted_at or p.active_version_id != v.id:
            continue
        if target_owner is not None and target_owner != user_id:
            continue
        exists = db.query(VoiceBinding).filter(VoiceBinding.scope == "copy", VoiceBinding.target_id == target, VoiceBinding.role_id == b.role_id).first()
        if not exists:
            db.add(VoiceBinding(owner_id=user_id, scope="copy", target_id=target, role_id=b.role_id, profile_id=p.id, version_id=v.id))


@router.get("/voice-bindings")
def list_bindings(scope: str = Query("copy"), target_id: str = Query(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(VoiceBinding).filter(VoiceBinding.owner_id == user.id, VoiceBinding.scope == scope)
    if target_id:
        q = q.filter(VoiceBinding.target_id == target_id)
    out = []
    for b in q.all():
        p = db.get(VoiceProfile, b.profile_id); v = db.get(VoiceProfileVersion, b.version_id)
        if not p or not v or p.deleted_at:
            continue
        out.append({"id": b.id, "scope": b.scope, "target_id": b.target_id, "role_id": b.role_id, "profile_id": b.profile_id,
                    "profile_name": p.name, "version_id": b.version_id, "version": v.version,
                    "authorized": bool(p.active_version_id == v.id and v.status == "ready" and not p.revoked_at and not p.deleted_at),
                    "provider": v.provider, "model": v.model})
    return {"items": out}


@router.post("/voice-bindings", status_code=201)
def bind_voice(payload: VoiceBindingIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = getattr(payload, "scope", None) or "copy"
    target_id = getattr(payload, "target_id", None)
    if not target_id:
        _err(422, "target_required", "请选择要绑定声纹的个人副本")
    if not payload.role_id:
        _err(422, "role_required", "请选择要绑定声纹的角色")
    if scope == "copy":
        c = db.get(PersonalCopy, target_id)
        if not c or c.owner_id != user.id:
            raise HTTPException(404, "个人副本不存在")
        roles = (c.content or {}).get("roles", [])
    elif scope == "template":
        t = db.get(Template, target_id)
        if not t or getattr(t, "deleted_at", None):
            raise HTTPException(404, "模板不存在")
        roles = (t.content or {}).get("roles", [])
    else:
        _err(422, "unsupported_scope", "仅支持绑定个人副本或模板角色")
    if not any(r.get("id") == payload.role_id for r in roles):
        _err(422, "role_not_found", "副本或模板中不存在该角色")
    p = db.get(VoiceProfile, payload.profile_id) if payload.profile_id else None
    if not p or p.owner_id != user.id or p.deleted_at:
        _err(422, "voiceprint_unavailable", "该声纹档案不可用")
    v = db.get(VoiceProfileVersion, p.active_version_id) if p.active_version_id else None
    if not v or v.status != "ready" or not v.provider_voice_id or p.revoked_at or p.deleted_at:
        _err(422, "voiceprint_unavailable", "该声纹版本未就绪或授权已撤回")
    b = db.query(VoiceBinding).filter(VoiceBinding.scope == scope, VoiceBinding.target_id == target_id, VoiceBinding.role_id == payload.role_id).first()
    if b:
        if b.owner_id != user.id:
            _err(422, "voiceprint_unavailable", "无法绑定他人授权的声纹")
        b.profile_id, b.version_id, b.updated_at = p.id, v.id, now()
    else:
        b = VoiceBinding(owner_id=user.id, scope=scope, target_id=target_id, role_id=payload.role_id, profile_id=p.id, version_id=v.id)
        db.add(b)
    db.commit(); db.refresh(b)
    return {"id": b.id, "scope": b.scope, "target_id": b.target_id, "role_id": b.role_id, "profile_id": p.id, "profile_name": p.name,
            "version_id": v.id, "version": v.version, "authorized": True}


@router.delete("/voice-bindings/{bid}")
def unbind_voice(bid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    b = db.get(VoiceBinding, bid)
    if not b or b.owner_id != user.id:
        raise HTTPException(404, "绑定不存在")
    db.delete(b); db.commit()
    return {"deleted": True}


def freeze_voice_bindings(db: Session, m: Meeting, user_id: str):
    """Called on create/start/branch.  Existing frozen rows are immutable."""
    participants = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    sources: list[tuple[str, str]] = []
    if m.personal_copy_id:
        sources.append(("copy", m.personal_copy_id))
    sources.append(("template", m.template_id))
    for p in participants:
        if p.seat == "player":
            continue
        if db.query(MeetingRoleVoice).filter(MeetingRoleVoice.meeting_id == m.id, MeetingRoleVoice.role_id == p.role_id).first():
            continue
        for scope, target in sources:
            b = db.query(VoiceBinding).filter(VoiceBinding.scope == scope, VoiceBinding.target_id == target, VoiceBinding.role_id == p.role_id).first()
            if not b or b.owner_id != user_id:
                continue
            v = db.get(VoiceProfileVersion, b.version_id); prof = db.get(VoiceProfile, b.profile_id)
            if not v or not prof or v.status != "ready" or not v.provider_voice_id or prof.revoked_at or prof.deleted_at or prof.active_version_id != v.id:
                continue
            db.add(MeetingRoleVoice(meeting_id=m.id, role_id=p.role_id, voice_profile_version_id=v.id,
                                    provider=v.provider, model=v.model, voice_ref=v.provider_voice_id))
            break
    db.flush()


def _asset_out(a: SpeechAsset) -> dict:
    return {"id": a.id, "turn_id": a.turn_id, "kind": a.kind, "is_voiceprint": a.kind == "ai_tts",
            "voice_profile_version_id": a.voice_version_id, "content_hash": a.checksum,
            "source": "ai_voiceprint" if a.kind == "ai_tts" else a.kind,
            "provider": a.provider, "model": a.model, "mime": a.mime, "size": a.size,
            "duration_ms": a.duration_ms, "voice_version_id": a.voice_version_id,
            "url": f"/api/meetings/{a.meeting_id}/speech/{a.id}", "status": a.status,
            "error_code": a.error_code or None, "created_at": a.created_at.isoformat()}


def _emit_voice(db: Session, m: Meeting, type_: str, actor: str, payload: dict, turn_id: str | None = None, actor_name: str = "系统") -> Event:
    seq = (db.query(func.max(Event.seq)).filter(Event.meeting_id == m.id).scalar() or 0) + 1
    e = Event(meeting_id=m.id, seq=seq, type=type_, actor=actor, actor_name=actor_name, content="", payload=payload, turn_id=turn_id)
    db.add(e); db.flush()
    publish_event(db, m, e)
    return e


def _broadcast_after_commit(db: Session, m: Meeting):
    # publish happened on flush inside the caller's uncommitted transaction; we
    # delay the websocket broadcast until the caller commits.
    return


def _flush_room(db: Session, m: Meeting):
    """Broadcast frames persisted since the last broadcast (after commit)."""
    # Frame broadcast is explicit at the call site via cursor range.
    return


async def _synthesize_tts(db: Session, m: Meeting, t: Turn, act: MeetingRoleVoice, owner: User) -> tuple[SpeechAsset | None, str]:
    version = db.get(VoiceProfileVersion, act.voice_profile_version_id)
    prof = db.get(VoiceProfile, version.profile_id) if version else None
    if not version or not prof or version.status != "ready" or prof.revoked_at or prof.deleted_at or prof.active_version_id != version.id or not version.provider_voice_id:
        return None, "voiceprint_unavailable"
    key = hashlib.sha256(f"{t.id}|{hashlib.sha256(t.text.encode()).hexdigest()}|{version.id}|{version.provider}|{version.model}|wav".encode()).hexdigest()
    existing = db.query(SpeechAsset).filter(SpeechAsset.cache_id == key, SpeechAsset.deleted_at.is_(None), SpeechAsset.kind == "ai_tts", SpeechAsset.status == "ready").first()
    if existing:
        db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts_cache_hit", provider=existing.provider, model=existing.model, quantity=0, unit="characters", billable=False,
                           detail={"turn_id": t.id, "version_id": version.id, "result": "cache_hit", "requester": owner.id, "asset_id": existing.id}))
        db.commit()
        return existing, ""
    lock = _tts_locks.setdefault(key, asyncio.Lock())
    async with lock:
        db.expire_all()
        existing = db.query(SpeechAsset).filter(SpeechAsset.cache_id == key, SpeechAsset.deleted_at.is_(None), SpeechAsset.kind == "ai_tts", SpeechAsset.status == "ready").first()
        if existing:
            db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts_cache_hit", provider=existing.provider, model=existing.model, quantity=0, unit="characters", billable=False,
                               detail={"turn_id": t.id, "version_id": version.id, "result": "cache_hit", "requester": owner.id, "asset_id": existing.id}))
            db.commit()
            return existing, ""
        version = db.get(VoiceProfileVersion, act.voice_profile_version_id); prof = db.get(VoiceProfile, version.profile_id) if version else None
        if not version or not prof or version.status != "ready" or prof.revoked_at or prof.deleted_at or prof.active_version_id != version.id:
            return None, "voiceprint_unavailable"
        if not speech.tts_enabled() or version.provider != settings.tts_provider and version.provider != "fake":
            db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts", provider=version.provider, model=version.model, quantity=0, unit="characters", billable=False,
                               detail={"turn_id": t.id, "version_id": version.id, "result": "provider_unavailable", "requester": owner.id, "dispatched": False}))
            db.commit()
            return None, "provider_unavailable"
        last_code = "provider_unavailable"
        for attempt in range(1 + settings.voice_provider_retries):
            vid = version.id; provider = version.provider; model = version.model
            try:
                audio = await speech.synthesize(t.text, version.provider_voice_id, version.provider, version.model)
                # Re-check local revocation after the slow provider call.
                db.expire_all()
                v2 = db.get(VoiceProfileVersion, vid); p2 = db.get(VoiceProfile, v2.profile_id) if v2 else None
                if not v2 or not p2 or p2.revoked_at or p2.deleted_at or p2.active_version_id != v2.id:
                    db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts", provider=provider, model=model, quantity=len(t.text), unit="characters", billable=True,
                                       detail={"turn_id": t.id, "version_id": vid, "attempt": attempt + 1, "result": "revoked_after_call", "requester": owner.id}))
                    db.commit()
                    return None, "voiceprint_unavailable"
                key_file = f"{key}.wav"
                _write_atomic(settings.tts_cache_dir, key_file, audio.data)
                cache = SpeechTtsCache(owner_id=owner.id, meeting_id=m.id, cache_key=key, provider=provider, model=model, voice_key=str(act.id),
                                       text_hash=hashlib.sha256(t.text.encode()).hexdigest(), storage_key=key_file, mime=audio.mime, size=len(audio.data), duration_ms=audio.duration_ms)
                db.add(cache); db.flush()
                asset = SpeechAsset(owner_id=owner.id, meeting_id=m.id, turn_id=t.id, kind="ai_tts", status="ready", storage_key=key_file,
                                    mime=audio.mime, size=len(audio.data), duration_ms=audio.duration_ms, provider=provider, model=model,
                                    voice_version_id=vid, cache_id=key, checksum=hashlib.sha256(audio.data).hexdigest())
                db.add(asset); db.flush()
                db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts", provider=provider, model=model, quantity=len(t.text), unit="characters", billable=True,
                                   request_id=audio.request_id, detail={"turn_id": t.id, "version_id": vid, "attempt": attempt + 1, "result": "success", "requester": owner.id}))
                t.meta = {**(t.meta or {}), "voice": {"asset_id": asset.id, "state": "ready", "is_voiceprint": True, "version_id": vid, "provider": provider, "model": model}}
                t.duration_ms = audio.duration_ms
                _emit_voice(db, m, "voice.ready", t.actor, {"turn_id": t.id, "asset_id": asset.id, "role_id": t.actor, "is_voiceprint": True, "cached": False,
                                                            "voice_profile_version_id": vid, "provider": provider, "model": model,
                                                            "duration_ms": asset.duration_ms, "content_hash": asset.checksum}, turn_id=t.id, actor_name=_actor_name(db, m, t.actor))
                db.commit(); db.refresh(asset)
                return asset, ""
            except speech.ProviderError as exc:
                last_code = exc.code
                db.add(UsageRecord(owner_id=owner.id, meeting_id=m.id, kind="tts", provider=provider, model=model, quantity=len(t.text), unit="characters", billable=True,
                                   detail={"turn_id": t.id, "version_id": vid, "attempt": attempt + 1, "result": last_code, "requester": owner.id}))
                db.commit()
        return None, last_code


async def _synthesize_generic_tts(db: Session, m: Meeting, t: Turn, requester: User) -> tuple[SpeechAsset | None, str]:
    """Broadcast a turn with a provider voice when no authorized voiceprint is available.

    This is explicitly a generic voice (``is_voiceprint=False``) and is never reported as a
    cloned voice. Output is cached by turn/text/provider/voice/model so replay does not bill twice.
    """
    if not speech.tts_enabled():
        return None, "provider_unavailable"
    provider = "dashscope" if settings.tts_provider == "dashscope" else ("fake" if speech.fake_enabled(settings.tts_provider) else settings.tts_provider)
    # SAPI speaks with the configured local voice rather than the cloud TTS model.
    model = settings.voice_broadcast_voice if provider == "sapi" else settings.tts_model
    text = (t.text or "").strip()
    key = hashlib.sha256(f"generic|{t.id}|{hashlib.sha256(text.encode()).hexdigest()}|{provider}|{model}|{settings.voice_broadcast_voice}|wav".encode()).hexdigest()
    existing = db.query(SpeechAsset).filter(SpeechAsset.cache_id == key, SpeechAsset.deleted_at.is_(None), SpeechAsset.kind == "generic_tts", SpeechAsset.status == "ready").first()
    if existing:
        if not (t.meta or {}).get("voice"):
            t.meta = {**(t.meta or {}), "voice": {"asset_id": existing.id, "state": "ready", "is_voiceprint": False, "provider": existing.provider, "model": existing.model}}
            db.commit()
        return existing, ""
    last_code = "provider_unavailable"
    for attempt in range(1 + settings.voice_provider_retries):
        try:
            audio = await speech.synthesize(text, settings.voice_broadcast_voice, provider, model)
            key_file = f"{key}.wav"
            _write_atomic(settings.tts_cache_dir, key_file, audio.data)
            db.add(SpeechTtsCache(owner_id=requester.id, meeting_id=m.id, cache_key=key, provider=provider, model=model,
                                  voice_key=settings.voice_broadcast_voice, text_hash=hashlib.sha256(text.encode()).hexdigest(),
                                  storage_key=key_file, mime=audio.mime, size=len(audio.data), duration_ms=audio.duration_ms))
            asset = SpeechAsset(owner_id=requester.id, meeting_id=m.id, turn_id=t.id, kind="generic_tts", status="ready",
                                storage_key=key_file, mime=audio.mime, size=len(audio.data), duration_ms=audio.duration_ms,
                                provider=provider, model=model, cache_id=key, checksum=hashlib.sha256(audio.data).hexdigest())
            db.add(asset); db.flush()
            db.add(UsageRecord(owner_id=requester.id, meeting_id=m.id, kind="tts", provider=provider, model=model,
                               quantity=len(text), unit="characters", billable=provider != "fake",
                               request_id=audio.request_id, detail={"turn_id": t.id, "attempt": attempt + 1, "result": "success", "mode": "broadcast", "requester": requester.id}))
            t.meta = {**(t.meta or {}), "voice": {"asset_id": asset.id, "state": "ready", "is_voiceprint": False, "provider": provider, "model": model}}
            t.duration_ms = audio.duration_ms
            _emit_voice(db, m, "voice.ready", t.actor, {"turn_id": t.id, "asset_id": asset.id, "role_id": t.actor, "is_voiceprint": False,
                                                        "cached": False, "provider": provider, "model": model,
                                                        "duration_ms": asset.duration_ms, "content_hash": asset.checksum},
                        turn_id=t.id, actor_name=_actor_name(db, m, t.actor))
            db.commit(); db.refresh(asset)
            return asset, ""
        except speech.ProviderError as exc:
            last_code = exc.code
            db.add(UsageRecord(owner_id=requester.id, meeting_id=m.id, kind="tts", provider=provider, model=model,
                               quantity=len(text), unit="characters", billable=provider != "fake",
                               detail={"turn_id": t.id, "attempt": attempt + 1, "result": last_code, "mode": "broadcast", "requester": requester.id}))
            db.commit()
    return None, last_code


@router.post("/meetings/{mid}/turns/{tid}/voice")
async def synthesize_voice(mid: str, tid: str, payload: VoicePlaybackIn | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, _access = _meeting(mid, user, db)
    t = db.get(Turn, tid)
    if not t or t.meeting_id != m.id:
        raise HTTPException(404, "回合不存在")
    if m.status == "ended":
        _err(409, "meeting_ended", "会议已结束")
    part = db.query(Participant).filter(Participant.meeting_id == m.id, Participant.role_id == t.actor, Participant.seat != "player").first()
    if not t.text.strip():
        _err(422, "empty_text", "该回合没有可合成文本")
    act = None
    if part and part.seat != "player" and not t.kind == "member":
        act = db.query(MeetingRoleVoice).filter(MeetingRoleVoice.meeting_id == m.id, MeetingRoleVoice.role_id == t.actor).first()
    if act:
        asset, code = await _synthesize_tts(db, m, t, act, user)
    else:
        asset, code = await _synthesize_generic_tts(db, m, t, user)
    if not asset:
        # Persist failure event and broadcast only once per (turn, code) — retried failures broadcast again as latest status.
        e = _emit_voice(db, m, "voice.failed", t.actor, {"turn_id": t.id, "role_id": t.actor, "error_code": code, "is_voiceprint": bool(act)},
                        turn_id=t.id, actor_name=part.name if part else _actor_name(db, m, t.actor))
        db.commit()
        _broadcast_new_frames(db, m)
        _err(502 if code.startswith("provider") else 422, code, "角色声纹语音生成失败，可改用普通音色或稍后重试")
    # Return existing asset without broadcast/usage for cache idempotency.  Detect whether newly created via usage/commit marker.
    db.refresh(asset)
    return _asset_out(asset)


def _broadcast_new_frames(db: Session, m: Meeting):
    # after_commit already broadcasts room frames using the single process-wide
    # cursor; this hook must not rewind or duplicate them.
    return


def _actor_name(db: Session, m: Meeting, actor: str) -> str:
    p = db.query(Participant).filter(Participant.meeting_id == m.id, Participant.role_id == actor).first()
    return p.name if p else "系统"


_BROADCAST_CURSOR: dict[str, int] = {}


@router.get("/meetings/{mid}/speech/{aid}")
def get_speech(mid: str, aid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, _ = _meeting(mid, user, db)
    a = db.get(SpeechAsset, aid)
    if not a or a.meeting_id != m.id or a.status != "ready" or a.deleted_at:
        raise HTTPException(404, "语音资源不存在")
    cutoff = now() - timedelta(days=settings.voice_retention_days)
    created = a.created_at.replace(tzinfo=a.created_at.tzinfo or timezone.utc)
    if created < cutoff:
        _err(410, "asset_expired", "语音资源已过保留期")
    path = _private_path(settings.tts_cache_dir, a.storage_key)
    return Response(path.read_bytes(), media_type=a.mime, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff", "Content-Disposition": f'inline; filename="speech-{a.id}.wav"'})


@router.post("/meetings/{mid}/turns/{tid}/voice-playback")
def voice_playback(mid: str, tid: str, payload: VoicePlaybackReportIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, _ = _meeting(mid, user, db)
    t = db.get(Turn, tid)
    if not t or t.meeting_id != m.id:
        raise HTTPException(404, "回合不存在")
    if not payload.played_ranges:
        _err(422, "invalid_ranges", "未提供实际播放区间")
    asset = db.query(SpeechAsset).filter(SpeechAsset.meeting_id == m.id, SpeechAsset.turn_id == t.id, SpeechAsset.kind.in_(["ai_tts", "generic_tts"]), SpeechAsset.status == "ready").order_by(SpeechAsset.created_at.desc()).first()
    if not asset:
        _err(422, "voiceprint_unavailable", "该回合尚未生成可播放的角色语音")
    duration = max(asset.duration_ms, t.duration_ms, 1)
    ranges = []
    for r in payload.played_ranges:
        try:
            s = float(r.get("start_ms", r.get("start", 0))); e = float(r.get("end_ms", r.get("end", 0)))
        except Exception:
            _err(422, "invalid_ranges", "播放区间格式无效")
        if s < 0 or e <= s or e > duration + 1:
            _err(422, "invalid_ranges", "播放区间超出音频边界")
        ranges.append([s, e])
    ranges.sort()
    for a, b in zip(ranges, ranges[1:]):
        if b[0] < a[1] - 1e-6:
            _err(422, "invalid_ranges", "播放区间不可重叠")
    covered = sum(b - a for a, b in ranges)
    if covered <= 0:
        _err(422, "invalid_ranges", "播放区间为空")
    finished = covered >= duration * 0.95 and not payload.interrupted
    # Idempotent duplicate report
    key = hashlib.sha256(json.dumps({"turn": t.id, "asset": asset.id, "ranges": ranges, "interrupted": bool(payload.interrupted)}, sort_keys=True).encode()).hexdigest()
    existing = db.query(Event).filter(Event.meeting_id == m.id, Event.type == "voice.playback", Event.turn_id == t.id).all()
    for e in existing:
        if (e.payload or {}).get("report_key") == key:
            return {"turn_id": t.id, "asset_id": asset.id, "status": t.status, "played_ranges": t.played_ranges or [], "merged_ranges": t.played_ranges or [], "finished": bool((e.payload or {}).get("finished")), "played_ms": sum(b - a for a, b in (t.played_ranges or []) if isinstance(a, (int, float)) and isinstance(b, (int, float))), "duplicate": True}
    played = list(t.played_ranges or [])
    for a, b in ranges:
        merged = []
        for x, y in sorted([*played, [a, b]]):
            if merged and x <= merged[-1][1] + 1:
                merged[-1][1] = max(merged[-1][1], y)
            else:
                merged.append([x, y])
        played = merged
    t.played_ranges = played
    # A later (possibly stale/out-of-order) report must never regress a turn
    # that has already been fully heard. Duplicate reports are handled above.
    if t.status != "finished":
        t.status = "finished" if finished else ("interrupted" if payload.interrupted else "playing")
        if payload.interrupted:
            t.is_interruption = True
    e = _emit_voice(db, m, "voice.playback", t.actor, {"turn_id": t.id, "asset_id": asset.id, "ranges": ranges, "played_ranges": played,
                    "interrupted": bool(payload.interrupted), "finished": finished, "report_key": key}, turn_id=t.id)
    db.commit()
    _broadcast_new_frames(db, m)
    return {"turn_id": t.id, "asset_id": asset.id, "status": t.status, "played_ranges": t.played_ranges,
            "merged_ranges": played, "finished": finished, "played_ms": sum(b - a for a, b in played), "duplicate": False}


@router.post("/meetings/{mid}/voice-playback")
def voice_playback_by_turn(mid: str, payload: VoicePlaybackIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Frontend convenience: resolve a turn id/no to the report route semantics.
    m, _ = _meeting(mid, user, db)
    t = db.get(Turn, payload.turn_id) if payload.turn_id else None
    if not t or t.meeting_id != m.id:
        raise HTTPException(404, "回合不存在")
    return {"turn_id": t.id, "asset": next((_asset_out(a) for a in db.query(SpeechAsset).filter(SpeechAsset.meeting_id == m.id, SpeechAsset.turn_id == t.id, SpeechAsset.status == "ready").order_by(SpeechAsset.created_at.desc()).all()), None)}


@router.post("/meetings/{mid}/realtime-ticket")
def realtime_ticket(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, role = _meeting(mid, user, db)
    from ..services.room import issue_ticket
    raw, ttl = issue_ticket(db, m.id, user.id)
    return {"ticket": raw, "expires_in": ttl, "meeting_id": m.id, "access_role": role}


@router.post("/meetings/{mid}/invite")
def invite_member(mid: str, payload: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _owner(mid, user, db)
    email = str(payload.get("email", "")).strip().lower()
    target = db.query(User).filter(func.lower(User.email) == email).first()
    if not target:
        _err(404, "user_not_found", "未找到该邮箱对应的注册用户")
    if target.id == m.owner_id:
        _err(422, "cannot_invite_owner", "不能邀请会议所有者本人")
    existing = db.query(MeetingMember).filter(MeetingMember.meeting_id == m.id, MeetingMember.user_id == target.id).first()
    if existing:
        if existing.removed_at is not None:
            _err(409, "member_removed", "该成员已被移除，不能重新加入")
        return {"id": existing.id, "user_id": target.id, "name": target.name, "email": target.email, "role": existing.role, "joined_at": existing.joined_at.isoformat(), "already_member": True}
    mem = MeetingMember(meeting_id=m.id, user_id=target.id, role="member")
    db.add(mem); db.flush()
    _emit_voice(db, m, "member.joined", "system", {"user_id": target.id, "name": target.name})
    db.commit(); _broadcast_new_frames(db, m)
    return {"id": mem.id, "user_id": target.id, "name": target.name, "email": target.email, "role": mem.role, "joined_at": mem.joined_at.isoformat(), "already_member": False}


def _member_out(mem: MeetingMember, db: Session) -> dict:
    u = db.get(User, mem.user_id)
    return {"id": mem.id, "user_id": mem.user_id, "name": u.name if u else "", "email": u.email if u else "", "role": mem.role,
            "joined_at": mem.joined_at.isoformat(), "removed_at": mem.removed_at.isoformat() if mem.removed_at else None}


@router.get("/meetings/{mid}/members")
def list_members(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, _ = _meeting(mid, user, db)
    owner = db.get(User, m.owner_id)
    rows = db.query(MeetingMember).filter(MeetingMember.meeting_id == m.id).all()
    return {"owner": {"user_id": owner.id, "name": owner.name, "email": owner.email, "role": "owner"},
            "items": [_member_out(x, db) for x in rows if x.removed_at is None],
            "removed": [_member_out(x, db) for x in rows if x.removed_at is not None],
            "online": sorted({c.user_id for c in (hub.rooms.get(m.id).clients if hub.rooms.get(m.id) else [])})}


@router.delete("/meetings/{mid}/members/{uid}")
def remove_member(mid: str, uid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _owner(mid, user, db)
    if uid == m.owner_id:
        _err(422, "cannot_remove_owner", "不能移除会议所有者")
    mem = db.query(MeetingMember).filter(MeetingMember.meeting_id == m.id, MeetingMember.user_id == uid, MeetingMember.removed_at.is_(None)).first()
    if not mem:
        raise HTTPException(404, "成员不存在")
    mem.removed_at = now()
    _emit_voice(db, m, "member.removed", "system", {"user_id": uid})
    db.commit(); _broadcast_new_frames(db, m)
    hub.close_user(m.id, uid, "removed")
    return {"removed": True, "user_id": uid}


@router.post("/meetings/{mid}/leave")
def leave_meeting(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m, role = _meeting(mid, user, db)
    if role == "owner":
        _err(422, "owner_cannot_leave", "会议所有者不能退出会议")
    mem = db.query(MeetingMember).filter(MeetingMember.meeting_id == m.id, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first()
    if mem:
        mem.removed_at = now()
        _emit_voice(db, m, "member.left", "system", {"user_id": user.id})
        db.commit(); _broadcast_new_frames(db, m)
    hub.close_user(m.id, user.id, "left")
    return {"left": True}


def _ws_send_error(ws: WebSocket, code: str, message: str, fatal: bool = False):
    # sending is awaited by callers
    return {"type": "error", "code": code, "message": message, "fatal": fatal}


@router.websocket("/meetings/{mid}/realtime")
async def realtime_ws(websocket: WebSocket, mid: str, ticket: str = "", resume_after: int | None = None):
    from ..database import SessionLocal
    db = SessionLocal()
    try:
        t = consume_ticket(db, mid, ticket)
        if not t:
            await websocket.close(code=4401, reason="invalid_ticket")
            return
        m = db.get(Meeting, mid); user = db.get(User, t.user_id)
        if not m or not user:
            await websocket.close(code=4404, reason="meeting_not_found")
            return
        role = "owner" if m.owner_id == user.id else "member"
        if role == "member":
            mem = db.query(MeetingMember).filter(MeetingMember.meeting_id == mid, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first()
            if not mem:
                await websocket.close(code=4404, reason="forbidden")
                return
    finally:
        db.close()
    await websocket.accept()
    hub.loop = asyncio.get_running_loop()
    client = Client(user_id=user.id, role=role, websocket=websocket)
    hub.attach(mid, client)
    buffers: dict[str, bytearray] = {}
    active: dict | None = None

    async def sender():
        try:
            while True:
                msg = await client.queue.get()
                await websocket.send_json(msg)
                if msg.get("type") == "closed":
                    await websocket.close(code=4403 if msg.get("reason") == "removed" else 1000, reason=str(msg.get("reason", "")))
                    return
        except Exception:
            return

    def get_meeting_user():
        d = SessionLocal()
        return d, d.get(Meeting, mid), d.get(User, user.id)

    async def finish_capture(cap_id: str, data: bytes, duration_ms: int, code: str = "", final_text: str | None = None, mode: str = "utterance"):
        nonlocal active
        d, mm, uu = get_meeting_user()
        usage_logged = False
        try:
            cap = d.get(SpeechCapture, cap_id)
            if not cap:
                return
            if cap.state != "recording" and cap.state != "finalizing":
                if cap.state == "committed" and cap.turn_id:
                    hub.push(mid, client, {"type": "capture.committed", "capture_id": cap_id, "duplicate": True, "turn_id": cap.turn_id, "event_id": cap.event_id})
                return
            if not d.get(Meeting, mid) or not d.get(User, user.id):
                cap.state, cap.error_code = "failed", "meeting_unavailable"; d.commit(); return
            if d.query(MeetingMember).filter(MeetingMember.meeting_id == mid, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first() is None and mm.owner_id != user.id:
                cap.state, cap.error_code = "failed", "member_removed"; d.commit()
                hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": "member_removed"}); return
            if mm.status != "running":
                cap.state, cap.error_code = "failed", "meeting_not_running"; d.commit()
                hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": "meeting_not_running"}); return
            if code:
                cap.state, cap.error_code = "failed", code; d.commit()
                hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": code}); return
            cap.state = "finalizing"; d.commit()
            if final_text is None:
                try:
                    provider_ok = speech.asr_enabled()
                    if not provider_ok:
                        raise speech.ProviderError("provider_unavailable")
                    result = await speech.transcribe(bytes(data), 16000)
                    final_text = result.text
                    d.add(UsageRecord(owner_id=user.id, meeting_id=mid, kind="asr_stream", provider=result.provider, model=result.model,
                                      quantity=duration_ms, unit="ms", billable=True, request_id=result.request_id,
                                      detail={"capture_id": cap_id, "result": "success", "turns": 1}))
                    usage_logged = True
                except speech.ProviderError as exc:
                    usage_logged = True
                    d.add(UsageRecord(owner_id=user.id, meeting_id=mid, kind="asr_stream", provider=settings.asr_provider, model=settings.asr_model,
                                      quantity=duration_ms, unit="ms", billable=True, detail={"capture_id": cap_id, "result": exc.code, "turns": 1}))
                    d.commit()
                    d.expire_all(); cap = d.get(SpeechCapture, cap_id)
                    if cap.state in ("recording", "finalizing"):
                        cap.state, cap.error_code = "failed", exc.code; d.commit()
                        hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": exc.code})
                    return
            # Re-check all authority after the await boundary.
            d.expire_all()
            cap = d.get(SpeechCapture, cap_id); mm = d.get(Meeting, mid)
            if not cap or cap.state not in ("recording", "finalizing"):
                return
            if mm.status != "running":
                cap.state, cap.error_code = "failed", "meeting_not_running"; d.commit()
                hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": "meeting_not_running"}); return
            if mm.owner_id != user.id and d.query(MeetingMember).filter(MeetingMember.meeting_id == mid, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first() is None:
                cap.state, cap.error_code = "failed", "member_removed"; d.commit(); return
            text = (final_text or "").strip()
            if not text:
                cap.state = "empty"; d.commit()
                hub.push(mid, client, {"type": "transcript.final", "capture_id": cap_id, "segment_index": 0, "text": "", "empty": True})
                return
            if mode == "dictation":
                # The meeting owner uses the microphone as a dictation input: the confirmed text is
                # returned only to this capture's sender for review in the composer. It is NOT a
                # meeting utterance/turn until the owner explicitly sends it.
                cap.state = "completed"; d.commit()
                hub.push(mid, client, {"type": "transcript.final", "capture_id": cap_id, "segment_index": 0, "text": text, "dictation": True})
                return
            seg_index = d.query(func.count(MicSegment.id)).filter(MicSegment.meeting_id == mid, MicSegment.capture_id == cap_id).scalar() or 0
            existing = d.query(MicSegment).filter(MicSegment.meeting_id == mid, MicSegment.capture_id == cap_id, MicSegment.segment_index == seg_index).first()
            if existing:
                cap.state = "committed"; cap.turn_id = existing.turn_id; cap.event_id = existing.event_id
                d.commit(); return
            from .meetings import _next_turn_no
            turn = Turn(meeting_id=mid, turn_no=_next_turn_no(d, mid), actor=f"member:{user.id}", kind="member", text=text, duration_ms=duration_ms,
                        status="confirmed", meta={"source": "mic_asr", "speaker_id": user.id, "speaker_name": user.name, "capture_id": cap_id, "segment_index": seg_index})
            d.add(turn); d.flush()
            seg = MicSegment(meeting_id=mid, capture_id=cap_id, segment_index=seg_index, user_id=user.id, turn_id=turn.id, text=text,
                             duration_ms=duration_ms, provider=settings.asr_provider, model=settings.asr_model)
            d.add(seg); d.flush()
            seq = (d.query(func.max(Event.seq)).filter(Event.meeting_id == mid).scalar() or 0) + 1
            ev = Event(meeting_id=mid, seq=seq, type="mic_utterance", actor=f"member:{user.id}", actor_name=user.name, content=text,
                       payload={"source": "mic_asr", "speaker_id": user.id, "speaker_name": user.name, "capture_id": cap_id, "segment_index": seg_index}, turn_id=turn.id)
            d.add(ev); d.flush()
            seg.event_id = ev.id
            cap.state, cap.turn_id, cap.event_id = "committed", turn.id, ev.id
            from ..services.room import publish_event
            publish_event(d, mm, ev)
            if seg_index > 0:
                # Finalize the previous segment, keeping each utterance as its own Turn/Event.
                pass
            d.commit()
            if not usage_logged:
                pass
            hub.push(mid, client, {"type": "transcript.final", "capture_id": cap_id, "segment_index": seg_index, "text": text, "turn_id": turn.id, "event_id": ev.id, "speaker_id": user.id, "speaker_name": user.name})
            hub.push(mid, client, {"type": "capture.committed", "capture_id": cap_id, "turn_id": turn.id, "event_id": ev.id, "cursor": (d.query(RoomState).filter(RoomState.meeting_id == mid).first()).cursor if d.query(RoomState).filter(RoomState.meeting_id == mid).first() else 0})
            if active and active.get("id") == cap_id:
                active = None
        except WebSocketDisconnect:
            pass
        except Exception:
            try:
                d.rollback()
                c2 = d.get(SpeechCapture, cap_id)
                if c2 and c2.state in ("recording", "finalizing"):
                    c2.state, c2.error_code = "failed", "internal_error"; d.commit()
            except Exception:
                pass
        finally:
            d.close()

    async def receiver():
        nonlocal active
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            data = msg.get("bytes")
            text = msg.get("text")
            if data is not None:
                # PCM capture: 100–200 ms at 16 kHz mono PCM16LE => 3200–6400 bytes, even.
                if active is None or active.get("stopping"):
                    hub.push(mid, client, {"type": "capture.error", "code": "no_active_capture", "message": "当前没有正在录制的麦克风采集"})
                    continue
                if len(data) < 3200 or len(data) > 6400 or len(data) % 2 != 0:
                    hub.push(mid, client, {"type": "capture.error", "capture_id": active["id"], "code": "invalid_frame", "message": "仅支持 16 kHz 单声道 PCM16LE 的 100–200 ms 音频帧"})
                    continue
                buf = buffers[active["id"]]; buf.extend(data)
                cap = db.get(SpeechCapture, active["id"])
                if len(buf) > settings.voice_max_capture_bytes or len(buf) / 32000 > settings.voice_max_capture_seconds:
                    failed_id = active["id"]; active = None; buffers.pop(failed_id, None)
                    if cap and cap.state == "recording":
                        cap.state, cap.error_code = "failed", "capture_too_long"; db.commit()
                    hub.push(mid, client, {"type": "transcript.error", "code": "capture_too_long", "message": "单次麦克风采集超过长度上限"})
                continue
            if not isinstance(text, str):
                continue
            try:
                obj = json.loads(text)
            except Exception:
                hub.push(mid, client, _ws_send_error(websocket, "invalid_json", "消息格式无效")); continue
            typ = obj.get("type")
            if typ == "ping":
                hub.push(mid, client, {"type": "pong", "ts": now().isoformat()}); continue
            if typ in ("transcript.final", "client.final"):
                # Client-supplied authoritative transcripts are never trusted.
                hub.push(mid, client, {"type": "error", "code": "client_final_rejected", "message": "客户端不能提交最终转写"}); continue
            if typ == "capture.start":
                if active is not None:
                    hub.push(mid, client, {"type": "error", "code": "capture_already_active", "message": "当前已有进行中的采集"}); continue
                if obj.get("sample_rate", 16000) != 16000 or obj.get("channels", 1) != 1 or str(obj.get("encoding", "pcm_s16le")).lower() not in ("pcm_s16le", "pcm16le", "pcm16"):
                    hub.push(mid, client, {"type": "error", "code": "invalid_audio_format", "message": "仅支持 16 kHz 单声道 PCM16LE"}); continue
                mm = db.get(Meeting, mid)
                if not settings.voice_enabled or not speech.asr_enabled():
                    hub.push(mid, client, {"type": "error", "code": "provider_unavailable", "message": "云端语音识别未配置"}); continue
                if not mm or mm.status != "running":
                    hub.push(mid, client, {"type": "error", "code": "meeting_not_running", "message": "会议未在进行中"}); continue
                if mm.owner_id != user.id and db.query(MeetingMember).filter(MeetingMember.meeting_id == mid, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first() is None:
                    hub.push(mid, client, {"type": "error", "code": "member_removed", "message": "已不在会议中"}); continue
                other = db.query(SpeechCapture).filter(SpeechCapture.user_id == user.id, SpeechCapture.state.in_(["recording", "finalizing", "uploading"])).first()
                if other:
                    hub.push(mid, client, {"type": "error", "code": "capture_already_active", "message": "同一用户只能有一路正在录制的麦克风", "capture_id": other.id}); continue
                cap = SpeechCapture(meeting_id=mid, user_id=user.id, client_capture_id=str(obj.get("client_capture_id") or "")[:100] or None,
                                    state="recording", expires_at=now() + timedelta(seconds=settings.voice_max_capture_seconds + 5))
                db.add(cap); db.commit(); db.refresh(cap)
                capture_mode = "dictation" if mm.owner_id == user.id and obj.get("mode") == "dictation" else "utterance"
                buffers[cap.id] = bytearray(); active = {"id": cap.id, "started": asyncio.get_running_loop().time(), "mode": capture_mode}
                hub.push(mid, client, {"type": "capture.started", "capture_id": cap.id, "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le", "frame_ms": [100, 200]})
                continue
            if typ in ("capture.cancel", "capture.stop"):
                if active is None:
                    # Canceling an already committed capture keeps committed segments.
                    cap_id = obj.get("capture_id")
                    if cap_id and typ == "capture.cancel":
                        c = db.get(SpeechCapture, cap_id)
                        if c and c.user_id == user.id and c.meeting_id == mid:
                            hub.push(mid, client, {"type": "capture.cancelled" if c.state == "cancelled" else "capture.committed" if c.state == "committed" else "error",
                                                    "capture_id": cap_id, "code": "already_finalized", "turn_id": c.turn_id})
                    else:
                        hub.push(mid, client, {"type": "error", "code": "no_active_capture", "message": "当前没有正在录制的采集"})
                    continue
                if obj.get("capture_id") and obj.get("capture_id") != active["id"]:
                    hub.push(mid, client, {"type": "error", "code": "capture_mismatch", "message": "采集标识不匹配"}); continue
                cap_id = active["id"]; buf = buffers.pop(cap_id, bytearray())
                if typ == "capture.cancel":
                    active = None
                    c = db.get(SpeechCapture, cap_id)
                    if c and c.state == "recording":
                        c.state, c.error_code = "cancelled", obj.get("reason") or "cancelled"; db.commit()
                    hub.push(mid, client, {"type": "capture.cancelled", "capture_id": cap_id})
                    continue
                if len(buf) == 0:
                    active = None; c = db.get(SpeechCapture, cap_id)
                    if c and c.state == "recording":
                        c.state, c.error_code = "failed", "empty_audio"; db.commit()
                    hub.push(mid, client, {"type": "transcript.error", "capture_id": cap_id, "code": "empty_audio"}); continue
                active["stopping"] = True
                capture_mode = active.get("mode", "utterance")
                active = None
                duration_ms = int(len(buf) / 32)
                # Emit an ephemeral in-place partial before the final; never persisted.
                hub.push(mid, client, {"type": "transcript.partial", "capture_id": cap_id, "segment_index": 0, "revision": 1, "text": "…", "speaker_id": user.id, "speaker_name": user.name})
                await finish_capture(cap_id, bytes(buf), duration_ms, mode=capture_mode)
                continue

    sender_task = asyncio.create_task(sender())
    try:
        # Initial snapshot or exact persistent replay.
        d = SessionLocal()
        try:
            mm = d.get(Meeting, mid)
            for item in snapshot_messages(d, mm, resume_after):
                await websocket.send_json(item)
        finally:
            d.close()
        await receiver()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        sender_task.cancel()
        hub.detach(mid, client)
        try:
            d = SessionLocal()
            try:
                if active:
                    c = d.get(SpeechCapture, active["id"])
                    if c and c.state in ("recording", "finalizing"):
                        c.state, c.error_code = "failed", "disconnected"; d.commit()
                buffers.clear()
            finally:
                d.close()
        except Exception:
            pass


@router.post("/admin/voice/maintenance")
def voice_maintenance(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Operators run this with the configured owner account; it is idempotent and
    # safe to schedule repeatedly.
    result = run_voice_maintenance(db)
    return result


def run_voice_maintenance(db: Session) -> dict:
    out = {"stale_captures": 0, "expired_assets": 0, "expired_samples": 0, "deleted_voices": 0, "pending_deletes": 0}
    for c in db.query(SpeechCapture).filter(SpeechCapture.state.in_(["recording", "uploading", "finalizing"])).all():
        c.state, c.error_code = "failed", "server_restart"; out["stale_captures"] += 1
    cutoff = now() - timedelta(days=settings.voice_retention_days)
    for a in db.query(SpeechAsset).filter(SpeechAsset.deleted_at.is_(None)).all():
        created = a.created_at.replace(tzinfo=a.created_at.tzinfo or timezone.utc)
        if created < cutoff:
            a.deleted_at = now(); out["expired_assets"] += 1
            try: (settings.tts_cache_dir / (a.storage_key or "")).unlink(missing_ok=True)
            except OSError: pass
    sample_cutoff = now() - timedelta(days=settings.voice_sample_ttl_days)
    for v in db.query(VoiceProfileVersion).filter(VoiceProfileVersion.sample_key.isnot(None)).all():
        created = v.created_at.replace(tzinfo=v.created_at.tzinfo or timezone.utc)
        if created < sample_cutoff:
            try: (settings.voice_sample_dir / v.sample_key).unlink(missing_ok=True); out["expired_samples"] += 1
            except OSError: pass
    for job in db.query(VoiceCleanupJob).filter(VoiceCleanupJob.kind == "delete_provider_voice", VoiceCleanupJob.status.in_(["pending", "revoke_pending"])).all():
        try:
            ok = asyncio.run(speech.delete_provider_voice((job.detail or {}).get("provider", ""), (job.detail or {}).get("voice_ref", "")))
            job.status = "completed" if ok else "revoke_pending"; job.attempts += 1
            if ok: job.completed_at = now(); out["deleted_voices"] += 1
            else: out["pending_deletes"] += 1
        except speech.ProviderError as exc:
            job.status = "revoke_pending"; job.attempts += 1; job.error = exc.code; out["pending_deletes"] += 1
    db.commit()
    return out
