from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Event, Meeting, MeetingMember, Participant, RoomFrame, RoomState, RoomTicket, Turn, User


def now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(eq=False)
class Client:
    user_id: str
    role: str
    websocket: Any
    queue: asyncio.Queue = field(default_factory=asyncio.Queue)


class Room:
    def __init__(self, meeting_id: str):
        self.meeting_id = meeting_id
        self.lock = asyncio.Lock()
        self.clients: set[Client] = set()


class RoomHub:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.loop: asyncio.AbstractEventLoop | None = None

    def room(self, mid: str) -> Room:
        return self.rooms.setdefault(mid, Room(mid))

    def attach(self, mid: str, client: Client):
        self.room(mid).clients.add(client)

    def detach(self, mid: str, client: Client):
        r = self.rooms.get(mid)
        if r:
            r.clients.discard(client)
            if not r.clients:
                self.rooms.pop(mid, None)

    def push(self, mid: str, client: Client, message: dict):
        try:
            if self.loop and self.loop.is_running():
                if self.loop is asyncio.get_running_loop():
                    client.queue.put_nowait(message)
                else:
                    self.loop.call_soon_threadsafe(client.queue.put_nowait, message)
            else:
                client.queue.put_nowait(message)
        except RuntimeError:
            pass

    def broadcast(self, mid: str, kind: str, payload: dict, cursor: int = 0):
        r = self.rooms.get(mid)
        if not r:
            return
        for c in list(r.clients):
            self.push(mid, c, {"type": "frame", "cursor": cursor, "kind": kind, "payload": payload})

    def close_user(self, mid: str, user_id: str, reason: str = "removed"):
        r = self.rooms.get(mid)
        if not r:
            return
        for c in list(r.clients):
            if c.user_id == user_id:
                self.push(mid, c, {"type": "closed", "reason": reason})

    def close_all(self, mid: str, reason: str = "meeting_ended"):
        r = self.rooms.get(mid)
        if not r:
            return
        for c in list(r.clients):
            self.push(mid, c, {"type": "closed", "reason": reason})


hub = RoomHub()
_broadcast_cursor: dict[str, int] = {}


def broadcast_committed(mid: str):
    """Called after a successful commit: replay committed persistent frames."""
    from ..database import SessionLocal
    db = SessionLocal()
    try:
        st = db.get(RoomState, mid)
        if not st:
            return
        last = _broadcast_cursor.get(mid, 0)
        if st.cursor <= last:
            return
        rows = db.query(RoomFrame).filter(RoomFrame.meeting_id == mid, RoomFrame.cursor > last, RoomFrame.cursor <= st.cursor).order_by(RoomFrame.cursor.asc()).all()
        for f in rows:
            msg = frame_message(f)
            hub.broadcast(mid, f.kind, {k: v for k, v in msg.items() if k not in ("type", "cursor", "kind")}, cursor=f.cursor)
        _broadcast_cursor[mid] = st.cursor
    finally:
        db.close()


def issue_ticket(db: Session, meeting_id: str, user_id: str) -> tuple[str, int]:
    raw = secrets.token_urlsafe(32)
    expires = now() + timedelta(seconds=settings.voice_ticket_seconds)
    db.add(RoomTicket(ticket_hash=hashlib.sha256(raw.encode()).hexdigest(), meeting_id=meeting_id, user_id=user_id, expires_at=expires))
    db.commit()
    return raw, settings.voice_ticket_seconds


def consume_ticket(db: Session, meeting_id: str, raw: str) -> RoomTicket | None:
    if not raw:
        return None
    h = hashlib.sha256(raw.encode()).hexdigest()
    t = db.query(RoomTicket).filter(RoomTicket.ticket_hash == h).with_for_update().first()
    if not t or t.meeting_id != meeting_id or t.used_at is not None or t.expires_at.replace(tzinfo=t.expires_at.tzinfo or timezone.utc) <= now():
        return None
    t.used_at = now()
    db.commit()
    return t


def _event_dict(e: Event) -> dict:
    return {"id": e.id, "seq": e.seq, "type": e.type, "actor": e.actor, "actor_name": e.actor_name,
            "content": e.content, "payload": e.payload or {}, "turn_id": e.turn_id,
            "created_at": e.created_at.isoformat() if e.created_at else None}


def _turn_dict(t: Turn, player_role: str) -> dict:
    return {"id": t.id, "turn_no": t.turn_no, "actor": t.actor, "kind": t.kind, "text": t.text,
            "duration_ms": t.duration_ms, "status": t.status, "is_interruption": t.is_interruption,
            "was_named": t.was_named, "is_proactive": t.is_proactive, "played_ranges": t.played_ranges or [],
            "meta": t.meta or {}, "is_player": t.actor == player_role,
            "created_at": t.created_at.isoformat() if t.created_at else None}


def _participant_dict(p: Participant) -> dict:
    return {"id": p.id, "role_id": p.role_id, "name": p.name, "seat": p.seat, "color": p.color,
            "title": p.title, "bio": p.bio, "style": p.style, "constraints": p.constraints,
            "voice": p.voice, "avatar": p.avatar, "stance": p.stance, "ai_enabled": p.ai_enabled}


def publish_event(db: Session, m: Meeting, e: Event) -> RoomFrame:
    """Append one persistent frame in the caller's transaction, then broadcast after commit is caller's job? No: flush is enough for broadcast, but callers commit right after."""
    st = db.get(RoomState, m.id)
    if not st:
        st = RoomState(meeting_id=m.id, cursor=0)
        db.add(st)
        db.flush()
    st.cursor += 1
    payload = {"event": _event_dict(e), "type": e.type}
    if e.turn_id:
        t = db.get(Turn, e.turn_id)
        if t:
            players = db.query(Participant).filter(Participant.meeting_id == m.id).all()
            pr = next((p.role_id for p in players if p.seat == "player"), m.role_id)
            payload["turn"] = _turn_dict(t, pr)
    f = RoomFrame(meeting_id=m.id, cursor=st.cursor, kind="event", payload=payload, event_id=e.id)
    db.add(f)
    db.flush()
    db.info.setdefault("room_dirty", set()).add(m.id)
    return f


def frame_message(f: RoomFrame) -> dict:
    return {"type": "frame", "cursor": f.cursor, "kind": f.kind, "event_id": f.event_id, **f.payload}


def room_snapshot(db: Session, m: Meeting) -> dict:
    participants = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    player_role = next((p.role_id for p in participants if p.seat == "player"), m.role_id)
    events = db.query(Event).filter(Event.meeting_id == m.id).order_by(Event.seq.asc()).all()
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    st = db.get(RoomState, m.id)
    members = db.query(MeetingMember).filter(MeetingMember.meeting_id == m.id, MeetingMember.removed_at.is_(None)).all()
    return {
        "type": "room.snapshot", "resync_required": False, "cursor": st.cursor if st else 0,
        "meeting_id": m.id, "owners": m.owner_id, "title": m.title, "status": m.status, "stage": m.stage,
        "participants": [_participant_dict(p) for p in participants], "player_role": player_role,
        "events": [_event_dict(e) for e in events], "turns": [_turn_dict(t, player_role) for t in turns],
        "members": [{"id": x.id, "user_id": x.user_id, "role": x.role, "joined_at": x.joined_at.isoformat()} for x in members],
    }


def snapshot_messages(db: Session, m: Meeting, resume_after: int | None) -> list[dict]:
    snap = room_snapshot(db, m)
    cur = snap["cursor"]
    if resume_after is None:
        return [snap]
    if resume_after < 0 or resume_after > cur or resume_after > 0 and not db.query(RoomFrame).filter(RoomFrame.meeting_id == m.id, RoomFrame.cursor == resume_after).first():
        snap["resync_required"] = True
        return [snap]
    frames = db.query(RoomFrame).filter(RoomFrame.meeting_id == m.id, RoomFrame.cursor > resume_after).order_by(RoomFrame.cursor.asc()).all()
    return [frame_message(f) for f in frames]
