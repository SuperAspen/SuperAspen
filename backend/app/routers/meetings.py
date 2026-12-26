from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..config import settings
from ..models import (
    Analysis, Event, GrowthEvidence, Meeting, MeetingMember, Participant, PersonalCopy, Question, SettingRule,
    Template, TemplateRevision, Turn, UsageRecord, User,
)
from ..schemas import AIPlaybackIn, AudioEndIn, BranchIn, CorrectionIn, EventIn, MeetCreateIn, QuestionAnswerIn, SummaryIn
from ..services.ai import DashScopeLLM, LocalFacilitator, _clip, get_provider
from ..services.validation import sanitize_public

router = APIRouter(prefix="/meetings", tags=["meetings"])

CAPABILITIES = [
    ("clarity", "表达清晰"), ("structure", "逻辑结构"), ("listening", "倾听共情"), ("questioning", "提问洞察"),
    ("influence", "说服影响"), ("adaptability", "临场应变"), ("pacing", "节奏掌控"), ("consensus", "共识推进"),
]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _own_meeting(mid: str, user: User, db: Session) -> Meeting:
    m = db.get(Meeting, mid)
    if not m or m.owner_id != user.id:
        raise HTTPException(404, "会议不存在")
    return m


def participant_out(p: Participant) -> dict:
    return {
        "id": p.id, "role_id": p.role_id, "name": p.name, "seat": p.seat, "color": p.color,
        "title": p.title, "bio": p.bio, "style": p.style, "constraints": p.constraints,
        "voice": p.voice, "avatar": p.avatar, "stance": p.stance, "ai_enabled": p.ai_enabled,
    }


def event_out(e: Event) -> dict:
    return {
        "id": e.id, "seq": e.seq, "type": e.type, "actor": e.actor, "actor_name": e.actor_name,
        "content": e.content, "payload": e.payload or {}, "turn_id": e.turn_id,
        "created_at": e.created_at.isoformat(),
    }


def turn_out(t: Turn, player_role: str) -> dict:
    return {
        "id": t.id, "turn_no": t.turn_no, "actor": t.actor, "kind": t.kind, "text": t.text,
        "duration_ms": t.duration_ms, "status": t.status, "is_interruption": t.is_interruption,
        "was_named": t.was_named, "is_proactive": t.is_proactive, "played_ranges": t.played_ranges or [],
        "meta": t.meta or {}, "is_player": t.actor == player_role, "created_at": t.created_at.isoformat(),
    }


def question_out(q: Question) -> dict:
    return {
        "id": q.id, "turn_id": q.turn_id, "kind": q.kind, "prompt": q.prompt, "target_text": q.target_text,
        "options": q.options or [], "status": q.status, "answer": q.answer,
        "created_at": q.created_at.isoformat(), "answered_at": q.answered_at.isoformat() if q.answered_at else None,
    }


def meeting_out(m: Meeting, db: Session) -> dict:
    participants = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    events = db.query(Event).filter(Event.meeting_id == m.id).order_by(Event.seq.asc()).all()
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc(), Turn.created_at.asc()).all()
    questions = db.query(Question).filter(Question.meeting_id == m.id).order_by(Question.created_at.asc()).all()
    analyses = db.query(Analysis).filter(Analysis.meeting_id == m.id).order_by(Analysis.created_at.desc()).all()
    player_role = next((p.role_id for p in participants if p.seat == "player"), m.role_id)
    config = m.config_snapshot or {}
    return {
        "id": m.id, "owner_id": m.owner_id, "title": m.title, "template_id": m.template_id,
        "template_revision_id": m.template_revision_id, "personal_copy_id": m.personal_copy_id,
        "source_type": m.source_type, "config_hash": m.config_hash,
        "role_id": m.role_id, "player_role": player_role, "variant_key": m.variant_key, "status": m.status,
        "stage": m.stage, "parent_meeting_id": m.parent_meeting_id, "branch_kind": m.branch_kind,
        "branch_from_event_id": m.branch_from_event_id, "remaining_sec": m.remaining_sec,
        "max_turns": m.max_turns, "current_actor": m.current_actor, "allow_recording": m.allow_recording,
        "created_at": m.created_at.isoformat(), "started_at": m.started_at.isoformat() if m.started_at else None,
        "ended_at": m.ended_at.isoformat() if m.ended_at else None,
        "participants": [participant_out(p) for p in participants],
        "events": [event_out(e) for e in events],
        "turns": [turn_out(t, player_role) for t in turns],
        "questions": [question_out(q) for q in questions],
        "analyses": [{"id": a.id, "kind": a.kind, "version": a.version, "status": a.status, "invalid_reason": a.invalid_reason} for a in analyses],
        "public_config": sanitize_public(config, role_id=player_role, variant_key=m.variant_key, owner=False),
        "rules": config.get("rules", {}),
        "role": next((participant_out(p) for p in participants if p.role_id == player_role), None),
    }


def _add_event(db: Session, m: Meeting, type_: str, actor: str, content: str = "", payload: dict | None = None,
               turn_id: str | None = None, client_event_id: str | None = None) -> Event:
    seq = (db.query(func.max(Event.seq)).filter(Event.meeting_id == m.id).scalar() or 0) + 1
    part = db.query(Participant).filter(Participant.meeting_id == m.id, Participant.role_id == actor).first()
    e = Event(meeting_id=m.id, seq=seq, type=type_, actor=actor, actor_name=part.name if part else "系统",
              content=content, payload=payload or {}, turn_id=turn_id, client_event_id=client_event_id)
    db.add(e)
    db.flush()
    from ..services.room import publish_event
    publish_event(db, m, e)
    return e


def _next_turn_no(db: Session, mid: str) -> int:
    return (db.query(func.max(Turn.turn_no)).filter(Turn.meeting_id == mid).scalar() or 0) + 1


def _add_turn(db: Session, m: Meeting, actor: str, text: str, *, kind: str = "statement", status: str = "confirmed",
              duration_ms: int = 0, is_interruption: bool = False, was_named: bool = False, meta: dict | None = None) -> Turn:
    t = Turn(meeting_id=m.id, turn_no=_next_turn_no(db, m.id), actor=actor, kind=kind, text=text, status=status,
             duration_ms=duration_ms, is_interruption=is_interruption, was_named=was_named, meta=meta or {})
    db.add(t)
    db.flush()
    return t


def _build_participants(db: Session, m: Meeting, content: dict, player_role: str):
    variant = next((v for v in content.get("variants", []) if v.get("key") == m.variant_key), None)
    clues = (variant or {}).get("private_clues", [])
    for r in content.get("roles", []):
        role_id = r.get("id")
        seat = "player" if role_id == player_role else ("host" if r.get("seat") == "host" and player_role != role_id else "ai")
        # If host was chosen as the player role, the original player becomes an AI participant.
        if role_id == player_role:
            seat = "player"
        elif r.get("seat") == "host":
            seat = "host"
        elif r.get("seat") == "player":
            seat = "ai"
        knowledge = list(r.get("knowledge") or [])
        if seat == "host":
            knowledge += [c.get("text", "") for c in clues if c.get("text")]
        else:
            knowledge += [c.get("text", "") for c in clues if c.get("owner_role") == role_id and c.get("text")]
        db.add(Participant(
            meeting_id=m.id, role_id=role_id, name=r.get("name", role_id), seat=seat,
            color=r.get("color", "#C8F169"), title=r.get("title", ""), bio=r.get("bio", ""),
            style=r.get("style", ""), constraints=r.get("constraints", ""), voice=r.get("voice", "云希"),
            avatar=r.get("avatar", ""), stance=r.get("stance", ""), knowledge=knowledge,
            ai_enabled=seat != "player",
        ))
    db.flush()


@router.get("/capabilities")
def capabilities(user: User = Depends(get_current_user)):
    return {"items": [{"key": k, "label": v} for k, v in CAPABILITIES]}


@router.post("")
def create_meeting(payload: MeetCreateIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .templates import get_current_rev
    content: dict
    template_id: str
    revision_id: str | None = None
    source_type = payload.source_type
    personal_copy_id = payload.personal_copy_id
    fallback_title = ""
    if personal_copy_id:
        copy = db.get(PersonalCopy, personal_copy_id)
        if not copy or copy.owner_id != user.id:
            raise HTTPException(404, "个人副本不存在")
        content = copy_module.deepcopy(copy.content or {})
        template_id = copy.template_id
        revision_id = copy.base_revision_id
        source_type = "copy"
        fallback_title = copy.title or ""
    else:
        tid = payload.template_id or (payload.source_type if payload.source_type not in ("template", "copy", "branch") else None)
        t = db.get(Template, tid) if tid else None
        if not t or (not t.is_public and t.owner_id != user.id):
            raise HTTPException(404, "模板不存在或未公开")
        rev = get_current_rev(db, t)
        if not rev:
            raise HTTPException(404, "模板尚无内容")
        content = copy_module.deepcopy(rev.content or {})
        template_id = t.id
        revision_id = rev.id
        source_type = "template"
        fallback_title = t.title or ""
    roles = content.get("roles", [])
    saved_rule = db.get(SettingRule, f"rules:{user.id}")
    if saved_rule and saved_rule.value:
        content["settings"] = {**(content.get("settings") or {}), **saved_rule.value}
    role_id = payload.role_id
    if not role_id:
        role = next((r for r in roles if r.get("seat") == "player"), roles[0] if roles else None)
        role_id = role.get("id") if role else None
    role = next((r for r in roles if r.get("id") == role_id), None)
    if not role:
        raise HTTPException(400, "请选择一个有效的参与角色")
    variants = content.get("variants", [])
    variant_key = payload.variant_key or "A"
    variant = next((v for v in variants if v.get("key") == variant_key), None)
    if not variant:
        if not variants:
            raise HTTPException(400, "模板缺少变体")
        variant = variants[0]
        variant_key = variant.get("key")
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    cfg_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    duration = int(content.get("duration_min") or 30)
    m = Meeting(
        owner_id=user.id, title=(payload.title or content.get("title") or fallback_title or "未命名会议")[:180], template_id=template_id,
        template_revision_id=revision_id, personal_copy_id=personal_copy_id, source_type=source_type,
        config_snapshot=content, config_hash=cfg_hash, role_id=role_id, variant_key=variant_key,
        status="preparing", stage=int(content.get("stage") or 1),
        remaining_sec=max(60, duration * 60), max_turns=payload.max_turns, allow_recording=bool(payload.allow_recording),
        current_actor=role_id,
    )
    db.add(m)
    db.flush()
    _build_participants(db, m, content, role_id)
    from .voice import freeze_voice_bindings
    freeze_voice_bindings(db, m, user.id)
    db.commit()
    db.refresh(m)
    return meeting_out(m, db)


@router.get("")
def list_meetings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    owned = db.query(Meeting).filter(Meeting.owner_id == user.id).all()
    joined_ids = [x.meeting_id for x in db.query(MeetingMember).filter(MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).all()]
    joined = db.query(Meeting).filter(Meeting.id.in_(joined_ids)).all() if joined_ids else []
    rows = sorted({x.id: x for x in [*owned, *joined]}.values(), key=lambda x: x.created_at, reverse=True)
    items = []
    for m in rows:
        player = next((p for p in db.query(Participant).filter(Participant.meeting_id == m.id).all() if p.seat == "player"), None)
        anal = db.query(Analysis).filter(Analysis.meeting_id == m.id).order_by(Analysis.created_at.desc()).first()
        items.append({
            "id": m.id, "title": m.title, "template_id": m.template_id, "status": m.status, "stage": m.stage,
            "source_type": m.source_type, "branch_kind": m.branch_kind, "parent_meeting_id": m.parent_meeting_id,
            "role_name": player.name if player else "", "role_id": m.role_id, "variant_key": m.variant_key,
            "created_at": m.created_at.isoformat(), "started_at": m.started_at.isoformat() if m.started_at else None,
            "ended_at": m.ended_at.isoformat() if m.ended_at else None,
            "overall_score": (anal.report or {}).get("overall_score") if anal and anal.kind == "review" and anal.status == "valid" else None,
            "access_role": "owner" if m.owner_id == user.id else "member",
            "owner_id": m.owner_id,
        })
    return {"items": items}


@router.get("/{mid}")
def get_meeting(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .voice import _meeting
    m, role = _meeting(mid, user, db)
    out = meeting_out(m, db)
    out["access_role"] = role
    return out


@router.post("/{mid}/start")
def start_meeting(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    if m.status == "ended":
        raise HTTPException(409, "会议已结束")
    if m.status == "preparing":
        m.status = "running"
        m.started_at = _now()
        from .voice import freeze_voice_bindings
        freeze_voice_bindings(db, m, user.id)
        m.ended_at = None
        _add_event(db, m, "system", "system", "会议开始，角色发言受冻结配置约束。", {"kind": "started"})
        host = db.query(Participant).filter(Participant.meeting_id == m.id, Participant.seat == "host").first()
        if host:
            opening = LocalFacilitator().reply(config=m.config_snapshot, actor=host.role_id, player_text="", history=[], progress=0, turn_no=0)
            t = _add_turn(db, m, host.role_id, opening, kind="opening", status="confirmed", meta={"provider": "local"})
            _add_event(db, m, "ai_utterance", host.role_id, opening, {"kind": "opening", "turn_no": t.turn_no}, turn_id=t.id)
            db.add(UsageRecord(owner_id=user.id, meeting_id=m.id, kind="llm", provider="local", model=LocalFacilitator.model,
                               quantity=len(opening), unit="chars", billable=False, detail={"turns": 1}))
            m.current_actor = m.role_id
        db.commit()
    db.refresh(m)
    return meeting_out(m, db)


def _compact_history(db: Session, m: Meeting, turns: list[Turn], provider, user: User) -> str:
    """For cloud models keep only a rolling summary plus the newest turns verbatim.

    The summary is persisted as an internal ``llm.memory`` event so later calls do not resend
    already-compressed history. The deterministic local facilitator never needs this.
    """
    recent_n = max(2, int(settings.llm_recent_turns))
    if len(turns) <= recent_n:
        return "\n".join(f"{t.turn_no}. {t.actor}: {t.text}" for t in turns)
    older, recent = turns[:-recent_n], turns[-recent_n:]
    prev_ev = db.query(Event).filter(Event.meeting_id == m.id, Event.type == "llm.memory").order_by(Event.seq.desc()).first()
    covered = int((prev_ev.payload or {}).get("covered_turn_no", 0)) if prev_ev else 0
    summary = (prev_ev.content if prev_ev else "") or ""
    added = [t for t in older if int(t.turn_no) > covered]
    if added:
        delta = "\n".join(f"{t.actor}: {_clip(t.text, 140)}" for t in added if (t.text or "").strip())
        if isinstance(provider, DashScopeLLM):
            try:
                summary = provider.chat([
                    {"role": "system", "content": "你是会议纪要压缩器。请把旧摘要和新增发言合并成简洁要点，只保留主要观点、分歧、决定和待办；不要遗漏关键数字与立场。"},
                    {"role": "user", "content": f"已有摘要：\n{summary or '（无）'}\n\n新增发言：\n{delta[:3500]}\n\n请输出不超过{settings.llm_summary_max_chars}字的中文摘要。"},
                ]).strip()[:settings.llm_summary_max_chars]
                db.add(UsageRecord(owner_id=user.id, meeting_id=m.id, kind="llm_summary", provider=provider.name,
                                   model=getattr(provider, "model", ""), quantity=len(delta), unit="chars", billable=True,
                                   detail={"compressed_turns": len(added), "covered_turn_no": older[-1].turn_no}))
            except Exception:
                pass
        if not isinstance(provider, DashScopeLLM) or not summary:
            merged = (summary + "\n" if summary else "") + delta
            summary = merged[-settings.llm_summary_max_chars:]
        seq = (db.query(func.max(Event.seq)).filter(Event.meeting_id == m.id).scalar() or 0) + 1
        db.add(Event(meeting_id=m.id, seq=seq, type="llm.memory", actor="system", actor_name="系统", content=summary,
                     payload={"covered_turn_no": older[-1].turn_no, "through_turn_id": older[-1].id,
                              "compressed_turns": len(added), "recent_kept": recent_n}))
        db.flush()
    recent_text = "\n".join(f"{t.actor}: {t.text}" for t in recent)
    return f"【较早发言摘要（已压缩{len(older)}条）】\n{summary}\n【最近{len(recent)}条发言】\n{recent_text}"


@router.post("/{mid}/events")
def post_event(mid: str, payload: EventIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    if m.status != "running":
        raise HTTPException(409, "会议未在进行中")
    if payload.client_event_id:
        existing = db.query(Event).filter(Event.meeting_id == m.id, Event.client_event_id == payload.client_event_id).first()
        if existing:
            return {"deduplicated": True, "event": event_out(existing), "meeting": meeting_out(m, db)}
    text = (payload.content or "").strip()
    if payload.type == "utterance":
        if not text:
            raise HTTPException(400, "发言内容不能为空")
        if len(text) > 2000:
            raise HTTPException(400, "单次发言不超过 2000 字")
        t = _add_turn(db, m, m.role_id, text, kind="interruption" if payload.payload.get("is_interruption") else "statement",
                      duration_ms=int(payload.payload.get("duration_ms") or 0), was_named=bool(payload.payload.get("named")),
                      meta={"client_event_id": payload.client_event_id})
        e = _add_event(db, m, "utterance", m.role_id, text, payload.payload, turn_id=t.id, client_event_id=payload.client_event_id)
        m.current_actor = "host"
    else:
        e = _add_event(db, m, payload.type or "note", payload.actor or "system", text, payload.payload, client_event_id=payload.client_event_id)
    db.commit()
    db.refresh(m)
    return {"deduplicated": False, "event": event_out(e), "meeting": meeting_out(m, db)}


@router.post("/{mid}/audio/end")
def audio_end(mid: str, payload: AudioEndIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    text = (payload.transcript or "").strip()
    if not text:
        raise HTTPException(400, "未获得语音转写文本，请重试或改用文字输入")
    return post_event(mid, EventIn(type="utterance", content=text, client_event_id=payload.client_event_id or payload.turn_id,
                                    payload={"duration_ms": payload.duration_ms, "audio_input": "web_speech_transcript", "named": payload.named}), user, db)


@router.post("/{mid}/ai/reply")
def ai_reply(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = db.get(Meeting, mid)
    if not m:
        raise HTTPException(404, "会议不存在")
    if m.owner_id != user.id and not db.query(MeetingMember).filter(
            MeetingMember.meeting_id == m.id, MeetingMember.user_id == user.id, MeetingMember.removed_at.is_(None)).first():
        raise HTTPException(404, "会议不存在")
    if m.status != "running":
        raise HTTPException(409, "会议未在进行中")
    return _generate_ai_reply(m, user, db)


def _generate_ai_reply(m: Meeting, user: User, db: Session) -> dict:
    participants = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    player = next((p for p in participants if p.seat == "player"), None)
    host = next((p for p in participants if p.seat == "host"), None)
    ais = [p for p in participants if p.seat == "ai"]
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    if not turns or turns[-1].actor == m.role_id or str(turns[-1].actor).startswith("member:"):
        # Player just spoke; AI must respond.
        pass
    else:
        # AI already has the last word.
        return {"reply": None, "question": None, "meeting": meeting_out(m, db)}
    last_ai = next((t for t in reversed(turns) if t.actor != m.role_id), None)
    if host and (not last_ai or last_ai.actor == host.role_id):
        speaker = ais[(len([t for t in turns if t.actor != m.role_id]) - 1) % len(ais)] if ais else host
    else:
        speaker = host or (ais[0] if ais else None)
    if not speaker:
        raise HTTPException(400, "该会议没有可发言的 AI 角色")
    player_turns = [t for t in turns if t.actor == m.role_id or str(t.actor).startswith("member:")]
    last_player = player_turns[-1] if player_turns else None
    player_text = last_player.text if last_player else ""
    progress = max(0, len(player_turns) - 1)
    history = [{"actor": t.actor, "content": t.text} for t in turns]
    provider = get_provider()
    if isinstance(provider, LocalFacilitator):
        text = provider.reply(config=m.config_snapshot, actor=speaker.role_id, player_text=player_text, history=history,
                              progress=progress, turn_no=len(turns))
    else:
        sys = "你是一场表达训练会议的参会者。严格依据给定会议配置，不泄露隐藏线索。用中文简短发言，不超过120字。"
        # Cloud prompts are built from the speaker's sanitized view only: never send
        # hidden clues, other roles' knowledge or evaluation references to the model.
        cfg = sanitize_public(m.config_snapshot or {}, role_id=speaker.role_id, variant_key=m.variant_key, owner=False)
        cfg.pop("evaluation", None)
        try:
            compact = _compact_history(db, m, turns, provider, user)
            text = provider.chat([
                {"role": "system", "content": sys},
                {"role": "user", "content": f"你的角色：{speaker.title}/{speaker.stance}/{speaker.style}\n会议配置：{json.dumps(cfg, ensure_ascii=False)[:3500]}\n对话记忆（较早发言已压缩为摘要，最近发言保留原话）：\n{compact}\n玩家刚说：{player_text}\n请以{speaker.name}身份回应。"},
            ])
            text = str(text).strip()[:600] or "请继续说明你的依据。"
        except Exception:
            text = LocalFacilitator().reply(config=m.config_snapshot, actor=speaker.role_id, player_text=player_text, history=history, progress=progress, turn_no=len(turns))
            provider = LocalFacilitator()
    t = _add_turn(db, m, speaker.role_id, text, kind="ai_reply", status="confirmed",
                  was_named=bool(last_player and last_player.was_named),
                  meta={"provider": provider.name, "model": getattr(provider, "model", "")})
    _add_event(db, m, "ai_utterance", speaker.role_id, text, {"kind": "reply", "turn_no": t.turn_no, "is_proactive": t.was_named}, turn_id=t.id)
    db.add(UsageRecord(owner_id=user.id, meeting_id=m.id, kind="llm", provider=provider.name,
                       model=getattr(provider, "model", ""), quantity=len(text), unit="chars", billable=provider.name != "local", detail={"turns": 1}))
    # Auto-generated understanding questions.
    q = None
    rules = (m.config_snapshot or {}).get("settings") or {}
    if not isinstance(rules, dict):
        rules = {}
    freq = str(rules.get("understanding_frequency") or "standard")
    interval = 1 if freq == "high" else (3 if freq in ("low", "rare") else 2)
    if rules.get("auto_questions", True) and last_player and len(player_turns) % interval == 0:
        stage = m.stage
        if stage == 1:
            prompt = f"在继续之前，我想确认一下：你刚才说的「{_clip(player_text, 26)}」，用一句话概括你的核心主张是什么？"
            kind = "comprehension"
        elif stage == 2:
            prompt = "对方如果质疑你刚才的观点，最有力的反驳会是什么？你准备如何回应？"
            kind = "rebuttal"
        else:
            prompt = "请用 30 秒向没有参加前面讨论的决策者复述：现状、你的建议、以及为什么是现在。"
            kind = "synthesis"
        q = Question(meeting_id=m.id, turn_id=t.id, kind=kind, prompt=prompt, target_text=player_text, options=[], status="open")
        db.add(q)
        db.flush()
    m.current_actor = m.role_id
    db.commit()
    db.refresh(m)
    return {"reply": turn_out(t, m.role_id), "question": question_out(q) if q else None, "provider": provider.name, "meeting": meeting_out(m, db)}


@router.post("/{mid}/questions/{qid}/answer")
def answer_question(mid: str, qid: str, payload: QuestionAnswerIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    q = db.get(Question, qid)
    if not q or q.meeting_id != m.id:
        raise HTTPException(404, "问题不存在")
    if q.status != "open":
        raise HTTPException(409, "该问题已回答或跳过")
    q.status = "skipped" if payload.status == "skipped" else "answered"
    q.answer = (payload.answer or "").strip()
    q.answered_at = _now()
    if q.status == "answered":
        _add_event(db, m, "question_answer", m.role_id, q.answer, {"question_id": q.id, "kind": q.kind, "prompt": q.prompt}, turn_id=q.turn_id)
    elif q.status == "skipped":
        _add_event(db, m, "question_skipped", "system", "玩家跳过了本次理解确认。", {"question_id": q.id})
    db.commit()
    db.refresh(q)
    return {"question": question_out(q), "meeting": meeting_out(m, db)}


@router.post("/{mid}/ai/playback")
def ai_playback(mid: str, payload: AIPlaybackIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    t = None
    if payload.turn_id:
        t = db.get(Turn, payload.turn_id)
    elif payload.event_id:
        e = db.get(Event, payload.event_id)
        if e and e.turn_id:
            t = db.get(Turn, e.turn_id)
    elif payload.turn_no:
        t = db.query(Turn).filter(Turn.meeting_id == m.id, Turn.turn_no == payload.turn_no).first()
    if not t or t.meeting_id != m.id or t.actor == m.role_id:
        raise HTTPException(404, "AI 发言不存在")
    played = payload.played_text or ""
    interrupted = len(played) < max(1, int(len(t.text) * 0.8)) and payload.duration_ms > 0
    t.played_ranges = payload.played_ranges or []
    t.status = "interrupted" if interrupted else "played"
    t.meta = {**(t.meta or {}), "played_text": played, "playback_ms": payload.duration_ms}
    if interrupted:
        t.is_interruption = True
        _add_event(db, m, "ai_interrupted", m.role_id, played, {"turn_id": t.id, "played_text": played, "duration_ms": payload.duration_ms, "reason": "player_interrupt"})
    db.commit()
    db.refresh(t)
    return {"turn": turn_out(t, m.role_id), "meeting": meeting_out(m, db)}


@router.patch("/{mid}/timer")
def update_timer(mid: str, payload: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    try:
        remaining = max(0, min(4 * 3600, int(payload.get("remaining_sec", m.remaining_sec))))
    except (TypeError, ValueError):
        raise HTTPException(400, "无效的时间值")
    was_positive = m.remaining_sec > 0
    m.remaining_sec = remaining
    if was_positive and remaining == 0:
        _add_event(db, m, "system", "system", "会议计时已到，请尽快收束并确认行动项。", {"kind": "time_up"})
    db.commit()
    return {"remaining_sec": m.remaining_sec}


@router.get("/{mid}/suggestions")
def suggestions(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    player = [t for t in turns if t.actor == m.role_id]
    last = player[-1].text if player else ""
    config = m.config_snapshot or {}
    agenda = config.get("agenda") or []
    tips = []
    if last:
        if not any(ch.isdigit() for ch in last):
            tips.append("试着补一个具体事实或数字，让你的判断更可信。")
        if len(last) > 160:
            tips.append("你的发言有点长，试着用一句话先说结论。")
        if not any(w in last for w in ("因为", "所以", "例如", "根据")):
            tips.append("用「因为…例如…」补全你的论据链。")
        if not any(w in last for w in ("下一步", "负责", "时间", "决定")):
            tips.append("把观点落到行动：谁在什么时候完成什么？")
    covered = " ".join(t.text for t in turns)
    for a in agenda:
        if a.get("title", "")[:3] not in covered:
            tips.append(f"议程「{a.get('title')}」还没有被回应，可以主动带回正题。")
            break
    tips.append("把对方的追问当作澄清机会：先复述，再回答。")
    return {"tips": tips[:4], "private": True}


@router.post("/{mid}/end")
def end_meeting(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    if m.status == "ended":
        return meeting_out(m, db)
    if m.status == "preparing":
        m.started_at = _now()
    m.status = "ended"
    m.ended_at = _now()
    m.current_actor = None
    _add_event(db, m, "system", "system", "会议结束。", {"kind": "ended"})
    db.commit()
    db.refresh(m)
    return meeting_out(m, db)


def _turns_for_analysis(m: Meeting, db: Session) -> list[dict]:
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    events = db.query(Event).filter(Event.meeting_id == m.id, Event.turn_id.isnot(None)).all()
    e_by_turn = {e.turn_id: e.id for e in events if e.type in ("utterance", "ai_utterance")}
    return [{
        "id": t.id, "turn_no": t.turn_no, "actor": t.actor, "text": t.text, "kind": t.kind,
        "event_id": e_by_turn.get(t.id), "is_player": t.actor == m.role_id,
    } for t in turns]


@router.post("/{mid}/summary")
def generate_summary(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    if m.status != "ended":
        raise HTTPException(409, "请先结束会议再生成总结")
    existing = db.query(Analysis).filter(Analysis.meeting_id == m.id, Analysis.owner_id == user.id,
                                         Analysis.kind == "summary", Analysis.status == "valid").order_by(Analysis.created_at.desc()).first()
    if existing:
        return {"analysis_id": existing.id, "summary": existing.report, "version": existing.version}
    report = LocalFacilitator().summarize(config=m.config_snapshot, turns=_turns_for_analysis(m, db))
    version = db.query(func.count(Analysis.id)).filter(Analysis.meeting_id == m.id, Analysis.kind == "summary").scalar() + 1
    a = Analysis(meeting_id=m.id, owner_id=user.id, kind="summary", version=version, report=report)
    db.add(a)
    db.commit()
    return {"analysis_id": a.id, "summary": a.report, "version": a.version}


@router.patch("/{mid}/summary")
def edit_summary(mid: str, payload: SummaryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    a = db.query(Analysis).filter(Analysis.meeting_id == m.id, Analysis.owner_id == user.id,
                                  Analysis.kind == "summary", Analysis.status == "valid").order_by(Analysis.created_at.desc()).first()
    if not a:
        raise HTTPException(404, "请先生成总结")
    r = dict(a.report or {})
    r.update({"goal": payload.goal, "consensus": payload.consensus, "disagreements": payload.disagreements,
              "unconfirmed": payload.unconfirmed, "next_steps": payload.next_steps, "edited": True})
    a.report = r
    db.commit()
    return {"analysis_id": a.id, "summary": r, "version": a.version}


@router.post("/{mid}/review")
def generate_review(mid: str, force: bool = False, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    if m.status != "ended":
        raise HTTPException(409, "请先结束会议再生成复盘")
    existing = db.query(Analysis).filter(Analysis.meeting_id == m.id, Analysis.owner_id == user.id,
                                         Analysis.kind == "review", Analysis.status == "valid").order_by(Analysis.created_at.desc()).first()
    if existing and not force:
        return {"analysis_id": existing.id, "review": existing.report, "version": existing.version}
    turns = _turns_for_analysis(m, db)
    report = LocalFacilitator().review(config=m.config_snapshot, turns=turns)
    version = db.query(func.count(Analysis.id)).filter(Analysis.meeting_id == m.id, Analysis.kind == "review").scalar() + 1
    a = Analysis(meeting_id=m.id, owner_id=user.id, kind="review", version=version, report=report)
    db.add(a)
    db.flush()
    if not existing:
        dims = {d["key"]: d for d in report.get("dimensions", [])}
        for key, label in CAPABILITIES:
            d = dims.get(key, {})
            ev = next((t for t in reversed(turns) if t.get("is_player") and t.get("text")), None)
            db.add(GrowthEvidence(
                owner_id=user.id, capability=key, score=float(d.get("score", 0)), source_type="meeting_review",
                source_id=a.id, excerpt=ev["text"][:300] if ev else "", familiarity="new",
                guidance=str(((m.config_snapshot or {}).get("settings") or {}).get("coaching_guidance", "autonomous")),
                role_id=m.role_id,
                detail={"meeting_id": m.id, "label": label, "meeting_title": m.title, "event_id": ev.get("event_id") if ev else None,
                        "advice": d.get("advice", ""), "analysis_id": a.id},
            ))
    db.commit()
    return {"analysis_id": a.id, "review": report, "version": a.version}


@router.patch("/{mid}/events/{eid}")
def correct_event(mid: str, eid: str, payload: CorrectionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    e = db.get(Event, eid)
    if not e or e.meeting_id != m.id:
        raise HTTPException(404, "记录不存在")
    if e.type not in ("utterance", "ai_utterance"):
        raise HTTPException(400, "仅可修正发言记录")
    new_text = payload.new_text.strip()
    if not new_text:
        raise HTTPException(400, "修正后的文本不能为空")
    history = list((e.payload or {}).get("correction_history") or [])
    history.append({"from": e.content, "at": _now().isoformat()})
    e.payload = {**(e.payload or {}), "correction_history": history}
    e.content = new_text
    if e.turn_id:
        t = db.get(Turn, e.turn_id)
        if t:
            t.text = new_text
            t.meta = {**(t.meta or {}), "corrected": True}
    invalid = db.query(Analysis).filter(Analysis.meeting_id == m.id, Analysis.kind.in_(["summary", "review"]),
                                        Analysis.status == "valid").all()
    ids = [a.id for a in invalid]
    for a in invalid:
        a.status = "invalid"; a.invalid_reason = "原始会议记录已修正，需重新生成"; a.invalidated_at = _now()
    if ids:
        db.query(GrowthEvidence).filter(GrowthEvidence.source_type == "meeting_review", GrowthEvidence.source_id.in_(ids)).delete(synchronize_session=False)
    _add_event(db, m, "system", "system", "一条发言记录已修正，此前的总结与复盘已失效，请重新生成。", {"kind": "record_corrected", "event_id": e.id})
    db.commit()
    db.refresh(e)
    return {"event": event_out(e), "invalidated_analyses": len(invalid), "meeting": meeting_out(m, db)}


@router.post("/{mid}/branches")
def create_branch(mid: str, payload: BranchIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from .templates import get_current_rev
    m = _own_meeting(mid, user, db)
    kind = payload.kind or "replay"
    root = m
    # Branch from the root meeting for alternative variants/roles to avoid stacking snapshots.
    if kind in ("alternative_variant", "change_variant", "alternative_role", "change_role"):
        if kind in ("alternative_variant", "change_variant"):
            t = db.get(Template, m.template_id)
            if t:
                rev = get_current_rev(db, t)
                variant = next((v for v in ((rev.content or {}).get("variants") or []) if v.get("key") == payload.variant_key), None) if rev else None
                if not variant:
                    raise HTTPException(404, "目标变体不存在")
                content = copy_module.deepcopy(dict(rev.content))
                role_id = m.role_id
                title = payload.title or f"{m.title} · 变体 {variant.get('key')}"
            else:
                raise HTTPException(404, "源模板不存在")
            variant_key = variant.get("key")
        else:
            content = copy_module.deepcopy(m.config_snapshot or {})
            role_id = payload.role_id
            role = next((r for r in content.get("roles", []) if r.get("id") == role_id), None)
            if not role:
                raise HTTPException(400, "请选择一个有效的替换角色")
            variant_key = payload.variant_key or m.variant_key
            if not any(v.get("key") == variant_key for v in content.get("variants", [])):
                raise HTTPException(404, "目标变体不存在")
            title = payload.title or f"{m.title} · 以{role.get('name')}的身份"
        raw = json.dumps(content, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        nm = Meeting(
            owner_id=user.id, title=title[:180], template_id=m.template_id, template_revision_id=m.template_revision_id,
            personal_copy_id=m.personal_copy_id, source_type="branch", config_snapshot=content,
            config_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(), role_id=role_id, variant_key=variant_key,
            status="preparing", stage=int(content.get("stage") or m.stage), parent_meeting_id=m.id,
            branch_kind="alternative_role" if kind in ("alternative_role", "change_role") else "alternative_variant",
            branch_from_event_id=None, remaining_sec=max(60, int(content.get("duration_min") or 30) * 60),
            max_turns=m.max_turns, allow_recording=False, current_actor=role_id,
        )
        db.add(nm)
        db.flush()
        _build_participants(db, nm, content, role_id)
        from .voice import freeze_voice_bindings
        freeze_voice_bindings(db, nm, user.id)
        db.commit()
        db.refresh(nm)
        return meeting_out(nm, db)
    # Replay branch from a fork event.
    if payload.event_id:
        fork = db.get(Event, payload.event_id)
        if not fork or fork.meeting_id != m.id:
            raise HTTPException(404, "分支事件不存在")
    else:
        fork = db.query(Event).filter(Event.meeting_id == m.id, Event.type == "ai_utterance").order_by(Event.seq.desc()).first()
        if not fork:
            raise HTTPException(400, "当前没有可以重练的 AI 发言节点")
    nm = Meeting(
        owner_id=user.id, title=(payload.title or f"{m.title} · 重练")[:180], template_id=m.template_id,
        template_revision_id=m.template_revision_id, personal_copy_id=m.personal_copy_id, source_type="branch",
        config_snapshot=copy_module.deepcopy(m.config_snapshot), config_hash=m.config_hash,
        role_id=m.role_id, variant_key=m.variant_key, status="running", stage=m.stage, parent_meeting_id=m.id,
        branch_kind="replay", branch_from_event_id=fork.id, remaining_sec=min(m.remaining_sec, 1800) or 1800,
        max_turns=m.max_turns, allow_recording=False, started_at=_now(), current_actor=m.role_id,
    )
    db.add(nm)
    db.flush()
    _build_participants(db, nm, nm.config_snapshot, nm.role_id)
    from ..models import MeetingRoleVoice
    from .voice import freeze_voice_bindings
    for old in db.query(MeetingRoleVoice).filter(MeetingRoleVoice.meeting_id == m.id).all():
        if not db.query(MeetingRoleVoice).filter(MeetingRoleVoice.meeting_id == nm.id, MeetingRoleVoice.role_id == old.role_id).first():
            db.add(MeetingRoleVoice(meeting_id=nm.id, role_id=old.role_id, voice_profile_version_id=old.voice_profile_version_id,
                                    provider=old.provider, model=old.model, voice_ref=old.voice_ref))
    freeze_voice_bindings(db, nm, user.id)
    # Copy participants exactly as frozen, preserving player/AI seats even for alternative-role bases.
    old_parts = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    for p in old_parts:
        np = db.query(Participant).filter(Participant.meeting_id == nm.id, Participant.role_id == p.role_id).first()
        if np:
            for f in ("seat", "color", "title", "bio", "style", "constraints", "voice", "avatar", "stance", "knowledge", "ai_enabled"):
                setattr(np, f, copy_module.deepcopy(getattr(p, f)))
    old_events = db.query(Event).filter(Event.meeting_id == m.id, Event.seq <= fork.seq).order_by(Event.seq.asc()).all()
    old_turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    turn_map: dict[str, str] = {}
    for t in old_turns:
        ev_for_t = next((e for e in old_events if e.turn_id == t.id), None)
        if not ev_for_t:
            continue
        nt = Turn(meeting_id=nm.id, turn_no=_next_turn_no(db, nm.id), actor=t.actor, kind=t.kind, text=t.text,
                  duration_ms=t.duration_ms, status="confirmed" if t.status in ("interrupted", "played") else t.status,
                  is_interruption=t.is_interruption, was_named=t.was_named, is_proactive=t.is_proactive,
                  played_ranges=list(t.played_ranges or []), meta=copy_module.deepcopy(t.meta or {}), created_at=t.created_at)
        db.add(nt)
        db.flush()
        turn_map[t.id] = nt.id
    for e in old_events:
        db.add(Event(meeting_id=nm.id, seq=e.seq, type=e.type, actor=e.actor, actor_name=e.actor_name, content=e.content,
                     payload=copy_module.deepcopy(e.payload or {}), turn_id=turn_map.get(e.turn_id) if e.turn_id else None,
                     created_at=e.created_at))
    db.flush()
    _add_event(db, nm, "system", "system", f"从「{_clip(fork.content, 30)}」处重新开始练习，调整你的表达再试一次。", {"kind": "branch_started", "source_meeting_id": m.id, "fork_event_id": fork.id})
    db.commit()
    db.refresh(nm)
    return meeting_out(nm, db)


# alias imported under a private name to avoid shadowing the `copy` module in create_meeting locals
import copy as copy_module
