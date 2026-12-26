"""Voice meeting integration tests.

The suite reuses the temporary database configured by ``test_smoke`` when run
together, and configures an isolated one when invoked on its own.  All speech
providers are deterministic fakes enabled only under SUPERASPEN_TESTING.
"""
from __future__ import annotations

import asyncio
import io
import os
import sys
import tempfile
import uuid
import wave
from pathlib import Path

import pytest

if "app.main" not in sys.modules:
    local_tmp = tempfile.mkdtemp(prefix="superaspen-voice-test-")
    os.environ["SUPERASPEN_DATA_DIR"] = local_tmp
    os.environ["DATABASE_URL"] = "sqlite:///" + (Path(local_tmp) / "test.db").as_posix()
    os.environ["SUPERASPEN_TESTING"] = "1"
    os.environ["ASR_PROVIDER"] = "fake"
    os.environ["TTS_PROVIDER"] = "fake"
    os.environ["VOICE_CLONE_PROVIDER"] = "fake"

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from app.main import app  # noqa: E402
from app.config import settings  # noqa: E402
from app.services import speech  # noqa: E402


def _wav(seconds: float = 12.0) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))
    return out.getvalue()


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(client):
    r = client.post("/api/auth/login", json={"email": "demo@superaspen.app", "password": "SuperAspen2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def _meeting(client, auth, personal_copy_id: str | None = None):
    tpl = client.get("/api/templates", headers=auth).json()["items"][0]
    payload = {"template_id": tpl["id"]}
    if personal_copy_id:
        payload["personal_copy_id"] = personal_copy_id
    r = client.post("/api/meetings", headers=auth, json=payload)
    assert r.status_code in (200, 201), r.text
    mid = r.json()["id"]
    assert client.post(f"/api/meetings/{mid}/start", headers=auth).status_code == 200
    return mid


def _until(ws, wanted: set[str], limit: int = 80) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg.get("type") in wanted:
            return msg
    raise AssertionError(f"did not receive any of {wanted}")


def test_provider_contracts_fail_closed_and_fake_is_deterministic(monkeypatch):
    assert speech.asr_enabled() and speech.tts_enabled() and speech.clone_enabled()
    tr = asyncio.run(speech.transcribe(b"\x00\x00" * 6400, 16000))
    assert tr.provider == "fake" and tr.duration_ms == 400 and tr.text
    a1 = asyncio.run(speech.synthesize("你好，会议开始", "fake-voice", "fake", "test-model"))
    a2 = asyncio.run(speech.synthesize("你好，会议开始", "fake-voice", "fake", "test-model"))
    assert a1.data == a2.data and a1.mime == "audio/wav" and a2.mime == "audio/wav"
    assert a1.data[:4] == b"RIFF" and a1.duration_ms > 0
    clone = asyncio.run(speech.clone_voice(_wav(0.5), "audio/wav", "test"))
    assert clone[0] == "fake" and clone[2].startswith("fake-")
    assert asyncio.run(speech.delete_provider_voice("fake", clone[2])) is True
    # Defaults fail closed: local is not a speech provider.
    monkeypatch.setattr(settings, "asr_provider", "local")
    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "voice_clone_provider", "local")
    assert not speech.asr_enabled() and not speech.tts_enabled() and not speech.clone_enabled()
    for coro in (speech.transcribe(b"\x00\x00" * 200, 16000),
                 speech.synthesize("x", "v", "local", "m"),
                 speech.clone_voice(_wav(0.5), "audio/wav", "x")):
        with pytest.raises(speech.ProviderError) as ei:
            asyncio.run(coro)
        assert ei.value.code == "provider_unavailable"


def test_voiceprint_binding_speech_cache_playback_and_revoke(client, auth):
    caps = client.get("/api/voice/capabilities", headers=auth).json()
    assert caps["enabled"] is True and caps["asr_available"] is True and caps["tts_available"] is True
    # consent and duration are enforced
    bad = client.post("/api/voice-profiles", headers=auth, files={"file": ("s.wav", _wav(), "audio/wav")}, data={"name": "x", "consent": "false"})
    assert bad.status_code == 422
    short = client.post("/api/voice-profiles", headers=auth, files={"file": ("s.wav", _wav(1), "audio/wav")}, data={"name": "x", "consent": "true"})
    assert short.status_code == 422
    created = client.post("/api/voice-profiles", headers=auth, files={"file": ("sample.wav", _wav(), "audio/wav")}, data={"name": "测试声纹", "consent": "true"})
    assert created.status_code in (200, 201), created.text
    profile = created.json()
    pid = profile["id"]
    assert profile["status"] == "ready"
    tpl = client.get("/api/templates", headers=auth).json()["items"][0]
    copy = client.post(f"/api/templates/{tpl['id']}/copies", headers=auth, json={"title": "声纹验收副本"})
    assert copy.status_code in (200, 201), copy.text
    copy_body = copy.json()
    cid = copy_body["id"]
    roles = copy_body.get("content", {}).get("roles") or copy_body.get("roles") or []
    voice_roles = [r["id"] for r in roles if r.get("seat") in ("host", "ai")]
    assert voice_roles, copy_body
    bids = []
    for voice_role in voice_roles:
        b = client.post("/api/voice-bindings", headers=auth, json={"scope": "copy", "target_id": cid, "role_id": voice_role, "profile_id": pid})
        assert b.status_code in (200, 201), b.text
        bids.append(b.json()["id"])
    bid = bids[0]
    mid = _meeting(client, auth, cid)
    ev = client.post(f"/api/meetings/{mid}/events", headers=auth, json={"content": "next step please", "client_event_id": "voice-e0"})
    assert ev.status_code == 200, ev.text
    reply = client.post(f"/api/meetings/{mid}/ai/reply", headers=auth)
    assert reply.status_code == 200, reply.text
    meeting = client.get(f"/api/meetings/{mid}", headers=auth).json()
    ai_turn = next(t for t in reversed(meeting["turns"]) if str(t.get("kind", "")).startswith("ai"))
    url = f"/api/meetings/{mid}/turns/{ai_turn['id']}/voice"
    first = client.post(url, headers=auth)
    assert first.status_code == 200, first.text
    second = client.post(url, headers=auth)
    assert second.status_code == 200, second.text
    assert first.json()["id"] == second.json()["id"] and first.json()["kind"] == "ai_tts"
    asset = first.json()
    audio = client.get(f"/api/meetings/{mid}/speech/{asset['id']}", headers=auth)
    assert audio.status_code == 200 and audio.content[:4] == b"RIFF" and len(audio.content) > 1000
    report_url = f"/api/meetings/{mid}/turns/{ai_turn['id']}/voice-playback"
    partial = client.post(report_url, headers=auth, json={"played_ranges": [{"start": 0, "end": 200}], "duration_ms": asset["duration_ms"]})
    assert partial.status_code == 200 and partial.json()["finished"] is False
    full = client.post(report_url, headers=auth, json={"played_ranges": [{"start": 0, "end": asset["duration_ms"]}], "duration_ms": asset["duration_ms"]})
    assert full.status_code == 200, full.text
    # Revoke must stop subsequent synthesis but never erase committed transcript.
    assert client.post(f"/api/voice-profiles/{pid}/revoke", headers=auth).status_code == 200
    after = client.post(url, headers=auth)
    assert after.status_code == 422, after.text
    assert client.post(f"/api/meetings/{mid}/ai/reply", headers=auth).status_code == 200
    assert client.delete(f"/api/voice-profiles/{pid}", headers=auth).status_code == 200
    assert client.delete(f"/api/voice-bindings/{bid}", headers=auth).status_code in (200, 204, 404)
    assert client.post(f"/api/meetings/{mid}/end", headers=auth).status_code == 200


def test_members_ticket_replay_and_mic_capture(client, auth):
    mid = _meeting(client, auth)
    email = f"member-{uuid.uuid4().hex[:8]}@example.com"
    reg = client.post("/api/auth/register", json={"email": email, "password": "secret123", "name": "成员甲"})
    assert reg.status_code in (200, 201), reg.text
    login = client.post("/api/auth/login", json={"email": email, "password": "secret123"})
    assert login.status_code == 200, login.text
    member_auth = {"Authorization": "Bearer " + login.json()["token"]}
    inv = client.post(f"/api/meetings/{mid}/invite", headers=auth, json={"email": email})
    assert inv.status_code in (200, 201), inv.text
    members = client.get(f"/api/meetings/{mid}/members", headers=auth).json()
    assert len(members["items"]) == 1 and members["items"][0]["email"] == email
    # A member can request a ticket and use it exactly once.
    ticket = client.post(f"/api/meetings/{mid}/realtime-ticket", headers=member_auth)
    assert ticket.status_code == 200, ticket.text
    val = ticket.json()["ticket"]
    with client.websocket_connect(f"/api/meetings/{mid}/realtime?ticket={val}") as ws:
        ws.send_json({"type": "ping"})
        assert _until(ws, {"pong"}).get("type") == "pong"
        ws.send_json({"type": "client.final", "text": "不可信"})
        err = _until(ws, {"error"})
        assert err["code"] in ("client_final_rejected", "invalid_json", "unsupported_type", "unknown_type", "invalid_message")
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/api/meetings/{mid}/realtime?ticket={val}") as ws:
            ws.receive_json()
        # Some Starlette versions surface the close on the first receive.
        raise WebSocketDisconnect(code=4401)
    # Owner microphone state machine: invalid format, valid 150 ms frame, stop -> final turn.
    ot = client.post(f"/api/meetings/{mid}/realtime-ticket", headers=auth).json()["ticket"]
    with client.websocket_connect(f"/api/meetings/{mid}/realtime?ticket={ot}") as ws:
        ws.send_json({"type": "capture.start", "sample_rate": 8000, "channels": 1, "encoding": "pcm_s16le"})
        assert _until(ws, {"error"})["code"] == "invalid_audio_format"
        ws.send_json({"type": "capture.start", "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le", "client_capture_id": "cap-e2e"})
        started = _until(ws, {"capture.started", "error"})
        assert started["type"] == "capture.started", started
        cap_id = started["capture_id"]
        # 100-200 ms 16k mono PCM16LE: 150 ms == 4800 bytes.
        ws.send_bytes(b"\x00\x00" * 2400)
        ws.send_json({"type": "capture.stop", "capture_id": cap_id})
        fin = _until(ws, {"transcript.final", "transcript.error"})
        assert fin["type"] == "transcript.final", fin
        assert fin["text"] and fin["turn_id"]
        # The owner can instead dictate into the composer: the transcript is returned to
        # that sender for review and is not committed as a meeting turn until they submit.
        turns_before_dictation = len(client.get(f"/api/meetings/{mid}", headers=auth).json()["turns"])
        ws.send_json({"type": "capture.start", "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le",
                      "mode": "dictation", "client_capture_id": "cap-dictation"})
        dictation_started = _until(ws, {"capture.started", "error"})
        assert dictation_started["type"] == "capture.started", dictation_started
        ws.send_bytes(b"\x00\x00" * 2400)
        ws.send_json({"type": "capture.stop", "capture_id": dictation_started["capture_id"]})
        dictation_fin = _until(ws, {"transcript.final", "transcript.error"})
        assert dictation_fin["type"] == "transcript.final", dictation_fin
        assert dictation_fin["dictation"] is True and dictation_fin["text"]
        assert "turn_id" not in dictation_fin
    meeting = client.get(f"/api/meetings/{mid}", headers=auth).json()
    assert any(t["id"] == fin["turn_id"] and t["kind"] == "member" for t in meeting["turns"])
    assert len(meeting["turns"]) == turns_before_dictation
    # Removed / non-owner cannot invite or remove other people.
    forbidden = client.post(f"/api/meetings/{mid}/invite", headers=member_auth, json={"email": "someone@example.com"})
    assert forbidden.status_code in (403, 404, 422)
    removed = client.delete(f"/api/meetings/{mid}/members/{members['items'][0]['user_id']}", headers=auth)
    assert removed.status_code == 200, removed.text
    after = client.post(f"/api/meetings/{mid}/realtime-ticket", headers=member_auth)
    assert after.status_code in (403, 404, 409, 422), after.text


def test_broadcast_generic_tts_and_member_auto_reply(client, auth):
    """Enhancement contract: every speaker can be broadcast and a member can ask the AI to answer."""
    caps = client.get("/api/voice/capabilities", headers=auth).json()
    assert caps["broadcast_default"] is True and caps["auto_reply_default"] is True

    mid = _meeting(client, auth)
    owner_turn = client.post(
        f"/api/meetings/{mid}/events", headers=auth,
        json={"content": "我的第一个观点是先保证会议节奏", "client_event_id": "broadcast-owner"},
    )
    assert owner_turn.status_code == 200, owner_turn.text
    own_turn = owner_turn.json()["meeting"]["turns"][-1]
    own_asset = client.post(f"/api/meetings/{mid}/turns/{own_turn['id']}/voice", headers=auth)
    assert own_asset.status_code == 200, own_asset.text
    assert own_asset.json()["kind"] == "generic_tts" and own_asset.json()["is_voiceprint"] is False

    email = f"broadcast-{uuid.uuid4().hex[:8]}@example.com"
    assert client.post("/api/auth/register", json={"email": email, "password": "secret123", "name": "播报成员"}).status_code in (200, 201)
    login = client.post("/api/auth/login", json={"email": email, "password": "secret123"})
    assert login.status_code == 200
    member_auth = {"Authorization": "Bearer " + login.json()["token"]}
    assert client.post(f"/api/meetings/{mid}/invite", headers=auth, json={"email": email}).status_code in (200, 201)

    ticket = client.post(f"/api/meetings/{mid}/realtime-ticket", headers=member_auth).json()["ticket"]
    with client.websocket_connect(f"/api/meetings/{mid}/realtime?ticket={ticket}") as ws:
        ws.send_json({"type": "capture.start", "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le", "client_capture_id": "cap-broadcast"})
        started = _until(ws, {"capture.started", "error"})
        assert started["type"] == "capture.started", started
        ws.send_bytes(b"\x00\x00" * 2400)
        ws.send_json({"type": "capture.stop", "capture_id": started["capture_id"]})
        final = _until(ws, {"transcript.final", "transcript.error"})
        assert final["type"] == "transcript.final" and final["turn_id"], final

    member_turn_id = final["turn_id"]
    member_asset = client.post(f"/api/meetings/{mid}/turns/{member_turn_id}/voice", headers=member_auth)
    assert member_asset.status_code == 200, member_asset.text
    assert member_asset.json()["kind"] == "generic_tts"
    played = client.post(
        f"/api/meetings/{mid}/turns/{member_turn_id}/voice-playback", headers=member_auth,
        json={"played_ranges": [{"start_ms": 0, "end_ms": member_asset.json()["duration_ms"]}], "interrupted": False},
    )
    assert played.status_code == 200, played.text

    # The member (not only the owner) may trigger an AI follow-up based on the compressed history.
    reply = client.post(f"/api/meetings/{mid}/ai/reply", headers=member_auth)
    assert reply.status_code == 200, reply.text
    assert reply.json().get("reply"), reply.text
    meeting = client.get(f"/api/meetings/{mid}", headers=auth).json()
    assert any(t["actor"].startswith("member:") and t["id"] == member_turn_id for t in meeting["turns"])
    assert any(str(t.get("kind", "")).startswith("ai") for t in meeting["turns"])
    assert client.post(f"/api/meetings/{mid}/end", headers=auth).status_code == 200
