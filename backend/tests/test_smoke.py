"""End-to-end API smoke tests. Runs against an isolated temporary SQLite DB."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

TMP = tempfile.mkdtemp(prefix="superaspen-test-")
os.environ["SUPERASPEN_DATA_DIR"] = TMP
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(TMP) / "test.db").as_posix()
os.environ["SUPERASPEN_TESTING"] = "1"
os.environ["ASR_PROVIDER"] = "fake"
os.environ["TTS_PROVIDER"] = "fake"
os.environ["VOICE_CLONE_PROVIDER"] = "fake"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(client):
    r = client.post("/api/auth/login", json={"email": "demo@superaspen.app", "password": "SuperAspen2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_meta(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/api/meta").json()["voice"]["cloud_asr"] is False
    assert client.get("/api/templates").status_code == 401


def test_auth_and_profile(client, auth):
    me = client.get("/api/auth/me", headers=auth)
    assert me.status_code == 200 and me.json()["email"] == "demo@superaspen.app"
    email = f"u{os.getpid()}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "secret123", "name": "测试用户"})
    assert r.status_code in (200, 201), r.text
    r = client.patch("/api/auth/me", headers=auth, json={"headline": "练习更清晰的表达"})
    assert r.status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong"}).status_code in (400, 401, 422)


def test_templates_validation_and_copies(client, auth):
    tpls = client.get("/api/templates", headers=auth).json()["items"]
    assert len(tpls) >= 3
    tid = tpls[0]["id"]
    detail = client.get(f"/api/templates/{tid}", headers=auth)
    assert detail.status_code == 200
    detail_json = detail.json()
    copy = client.post(f"/api/templates/{tid}/copies", headers=auth, json={"title": "我的副本"})
    assert copy.status_code in (200, 201), copy.text
    cid = copy.json()["id"]
    content = client.get(f"/api/copies/{cid}", headers=auth).json()["content"]
    assert content.get("agenda") and content.get("roles")
    bad = client.post("/api/templates/validate", headers=auth, json={"content": {"roles": []}})
    assert bad.status_code in (200, 422)
    created = client.post("/api/templates", headers=auth, json={"title": "测试模板", "summary": "s", "category": "测试", "content": content})
    assert created.status_code in (200, 201), created.text
    new_id = created.json()["id"]
    upd = client.put(f"/api/templates/{new_id}", headers=auth, json={"patch": {"goal": "修订后的目标"}, "change_note": "改目标"})
    assert upd.status_code == 200, upd.text
    revs = client.get(f"/api/templates/{new_id}/revisions", headers=auth).json()
    assert revs["items"][0]["version"] >= 2
    changed = client.patch(f"/api/copies/{cid}", headers=auth, json={"patch": {"goal": "个人目标：把验证结论讲清楚"}})
    assert changed.status_code == 200, changed.text
    old = client.get(f"/api/copies/{cid}/versions", headers=auth).json()["items"][-1]["version"]
    restored = client.post(f"/api/copies/{cid}/restore/{old}", headers=auth, json={})
    assert restored.status_code == 200, restored.text
    # original public template must be untouched
    assert client.get(f"/api/templates/{tid}", headers=auth).json()["goal"] == content["goal"]


def test_meeting_flow_and_growth(client, auth):
    tpls = client.get("/api/templates", headers=auth).json()["items"]
    created = client.post("/api/meetings", headers=auth, json={"template_id": tpls[0]["id"]})
    assert created.status_code in (200, 201), created.text
    m = created.json()
    mid = m["id"]
    assert m["template_revision_id"]
    started = client.post(f"/api/meetings/{mid}/start", headers=auth)
    assert started.status_code == 200, started.text
    m = started.json()
    assert m["status"] == "running"
    for i, text in enumerate(["我先同步一下目标，希望大家对齐交付节奏。", "我的建议是分两步：先验证关键假设，再排期。", "我理解你担心风险，能具体说说是哪一项吗？", "那我们确认下一步由小王周三前给出验证结果。"]):
        r = client.post(f"/api/meetings/{mid}/events", headers=auth, json={"content": text, "client_event_id": f"e{i}", "payload": {"duration_ms": 5000, "named": True}})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/meetings/{mid}/ai/reply", headers=auth)
        assert r.status_code == 200, r.text
    me = client.get(f"/api/meetings/{mid}", headers=auth).json()
    assert len(me["turns"]) >= 5
    # duplicate event id must be deduplicated
    dup = client.post(f"/api/meetings/{mid}/events", headers=auth, json={"content": "重复", "client_event_id": "e0"})
    assert dup.status_code == 200 and dup.json()["deduplicated"] is True
    r = client.get(f"/api/meetings/{mid}/suggestions", headers=auth)
    assert r.status_code == 200 and "tips" in r.json()
    ai_turn = next(t for t in reversed(me["turns"]) if not t.get("is_player"))
    r = client.post(f"/api/meetings/{mid}/ai/playback", headers=auth, json={"turn_id": ai_turn["id"], "actor": "ai", "text": ai_turn["text"], "played_text": ai_turn["text"], "played_ranges": [{"start": 0, "end": len(ai_turn["text"])}], "duration_ms": 1000})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/meetings/{mid}/end", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "ended"
    r = client.post(f"/api/meetings/{mid}/summary", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["summary"]["goal"]
    r = client.post(f"/api/meetings/{mid}/review", headers=auth)
    assert r.status_code == 200, r.text
    review = r.json()["review"]
    assert len(review["dimensions"]) == 8 and 0 <= review["overall_score"] <= 100
    g = client.get("/api/growth", headers=auth).json()
    assert g["evidence_count"] >= 8 and g["capabilities"][0]["score"] is not None

    # replay branch from an earlier event: fork must not exceed parent contents
    parent = client.get(f"/api/meetings/{mid}", headers=auth).json()
    target = parent["events"][1]
    b = client.post(f"/api/meetings/{mid}/branches", headers=auth, json={"kind": "replay", "event_id": target["id"]})
    assert b.status_code in (200, 201), b.text
    branch = b.json()
    assert branch["id"] != mid and branch["branch_kind"] == "replay"
    assert len(branch["events"]) <= len(parent["events"])
    assert branch["parent_meeting_id"] == mid

    # correction invalidates derived analyses
    eid = next(e["id"] for e in reversed(parent["events"]) if e["type"] == "utterance")
    corr = client.patch(f"/api/meetings/{mid}/events/{eid}", headers=auth, json={"new_text": "更正：下一步由小王周四前给出验证结果。"})
    assert corr.status_code == 200, corr.text
    assert corr.json()["invalidated_analyses"] >= 1
    # export & delete branch
    ex = client.get(f"/api/meetings/{mid}/export?format=md", headers=auth)
    assert ex.status_code == 200 and len(ex.content) > 20
    d = client.delete(f"/api/meetings/{mid}", headers=auth)
    assert d.status_code == 200 and d.json()["deleted"] is True
    assert client.get(f"/api/meetings/{mid}", headers=auth).status_code == 404


def test_exercises_rules_privacy(client, auth):
    cat = client.get("/api/exercises/catalog", headers=auth)
    assert cat.status_code == 200 and len(cat.json()["items"]) >= 4
    exs = cat.json()["items"]
    r = client.post("/api/exercises/start", headers=auth, json={"exercise_type": exs[0]["key"], "source_type": "hall", "answer": "我认为我们应该先确认目标，再拆解行动。"})
    assert r.status_code in (200, 201), r.text
    aid = r.json()["id"]
    sub = client.post(f"/api/exercises/{aid}/submit", headers=auth, json={"answer": "我认为第一步是先确认目标，因为目前信息不足；第二步拆解行动，由小张周三前完成验证。"})
    assert sub.status_code == 200, sub.text
    assert sub.json()["attempt"]["feedback"]["rubric_complete"] is True
    retry = client.post(f"/api/exercises/{aid}/retry", headers=auth)
    assert retry.status_code in (200, 201), retry.text
    assert retry.json()["retry_of_id"] == aid
    r = client.put("/api/rules", headers=auth, json={"difficulty": "hard", "pressure": "high", "understanding_frequency": "low", "coaching_guidance": "guided", "auto_questions": True, "retention_audio_days": 7})
    assert r.status_code == 200 and r.json()["persisted"] is True
    r = client.get("/api/usage", headers=auth)
    assert r.status_code == 200 and "summary" in r.json()
    r = client.get("/api/account/export", headers=auth)
    assert r.status_code == 200 and len(r.content) > 10
    # delete account on fresh user
    email = f"del{os.getpid()}@example.com"
    reg = client.post("/api/auth/register", json={"email": email, "password": "secret123", "name": "待删除"})
    h2 = {"Authorization": "Bearer " + reg.json()["token"]}
    d = client.delete("/api/account", headers=h2)
    assert d.status_code == 200 and d.json()["deleted"] is True


# ---------------- acceptance regressions (T-004) ----------------
def _register(client, prefix: str):
    email = f"{prefix}-{os.getpid()}-{uuid.uuid4().hex[:6]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": "secret123", "name": prefix})
    assert r.status_code in (200, 201), r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def _own_template(client, auth, title="验收模板"):
    """Create a private template owned by demo from a seeded public template's copy."""
    tpls = client.get("/api/templates", headers=auth).json()["items"]
    tid = tpls[0]["id"]
    copy = client.post(f"/api/templates/{tid}/copies", headers=auth, json={"title": "验收副本"})
    assert copy.status_code in (200, 201), copy.text
    cid = copy.json()["id"]
    content = client.get(f"/api/copies/{cid}", headers=auth).json()["content"]
    created = client.post("/api/templates", headers=auth, json={"title": title, "summary": "初稿摘要", "category": "验收", "content": content})
    assert created.status_code in (200, 201), created.text
    return created.json(), content


def test_template_draft_sequence_publish_and_public_isolation(client, auth):
    created, _ = _own_template(client, auth, "草稿发布测试")
    tid = created["id"]
    rev1 = created["current_revision_id"]
    other = _register(client, "viewer")
    # private draft is invisible to other accounts
    assert client.get(f"/api/templates/{tid}", headers=other).status_code == 404

    # save #1: metadata + content become a pending draft, active revision unchanged
    r = client.put(f"/api/templates/{tid}", headers=auth, json={"title": "草稿标题一", "summary": "摘要一", "patch": {"goal": "草稿目标 A"}, "change_note": "第一次保存"})
    assert r.status_code == 200, r.text
    d1 = r.json()
    assert d1["revision"]["version"] == 2
    assert d1["title"] == "草稿标题一" and d1["summary"] == "摘要一"
    assert d1["current_revision_id"] == rev1

    # save #2 without title must build on latest draft (not on rev1) and keep title draft
    r = client.put(f"/api/templates/{tid}", headers=auth, json={"summary": "摘要二", "patch": {"goal": "草稿目标 B"}, "change_note": "第二次保存"})
    assert r.status_code == 200, r.text
    d2 = r.json()
    assert d2["revision"]["version"] == 3, "second save must not overwrite v2"
    assert d2["title"] == "草稿标题一" and d2["summary"] == "摘要二"
    assert d2["goal"] == "草稿目标 B"
    assert d2["current_revision_id"] == rev1

    # editor sends the active revision id after save; backend must publish latest draft
    r = client.post(f"/api/templates/{tid}/publish", headers=auth, json={"revision_id": d2["current_revision_id"]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["revision"]["version"] == 3
    assert p["current_revision_id"] == p["revision"]["id"] != rev1
    assert p["title"] == "草稿标题一" and p["summary"] == "摘要二" and p["goal"] == "草稿目标 B"
    revs = client.get(f"/api/templates/{tid}/revisions", headers=auth).json()["items"]
    published_rev = next(rev for rev in revs if rev["version"] == 3)
    assert "_draft_meta" not in (published_rev.get("content") or {})
    assert "_draft_meta" not in (p.get("content") or {})

    # other accounts now see published version
    seen = client.get(f"/api/templates/{tid}", headers=other)
    assert seen.status_code == 200 and seen.json()["goal"] == "草稿目标 B"

    # a further draft of a public template must not replace the active public version
    r = client.put(f"/api/templates/{tid}", headers=auth, json={"title": "草稿标题二", "patch": {"goal": "未发布目标 C"}})
    assert r.status_code == 200, r.text
    d3 = r.json()
    assert d3["revision"]["version"] == 4 and d3["current_revision_id"] == p["current_revision_id"]
    still = client.get(f"/api/templates/{tid}", headers=other)
    assert still.status_code == 200
    assert still.json()["goal"] == "草稿目标 B" and still.json()["title"] == "草稿标题一"
    # publish again using active id -> v4 goes live
    r = client.post(f"/api/templates/{tid}/publish", headers=auth, json={"revision_id": d3["current_revision_id"]})
    assert r.status_code == 200 and r.json()["revision"]["version"] == 4
    live = client.get(f"/api/templates/{tid}", headers=other).json()
    assert live["goal"] == "未发布目标 C" and live["title"] == "草稿标题二"


def test_media_ownership_and_validation(client, auth):
    png = b"\x89PNG\r\n\x1a\n" + b"superaspen-acceptance"
    r = client.post("/api/media/upload", headers=auth, files={"file": ("avatar.png", png, "image/png")}, data={"kind": "image"})
    assert r.status_code == 200, r.text
    m = r.json()
    mid, url = m["id"], m["url"]
    # owner can read metadata and bytes
    assert client.get(f"/api/media/{mid}", headers=auth).status_code == 200
    f = client.get(url, headers=auth)
    assert f.status_code == 200 and f.content == png
    # anonymous and other accounts must not read private media
    other = _register(client, "mediaother")
    assert client.get(url).status_code in (401, 403)
    assert client.get(url, headers=other).status_code == 404
    assert client.get(f"/api/media/{mid}", headers=other).status_code == 404
    assert client.delete(f"/api/media/{mid}", headers=other).status_code == 403
    # validation errors
    bad = client.post("/api/media/upload", headers=auth, files={"file": ("x.png", png, "image/png")}, data={"kind": "audio"})
    assert bad.status_code == 415
    bad = client.post("/api/media/upload", headers=auth, files={"file": ("x.txt", b"hello", "text/plain")}, data={"kind": "image"})
    assert bad.status_code == 415
    empty = client.post("/api/media/upload", headers=auth, files={"file": ("x.png", b"", "image/png")}, data={"kind": "image"})
    assert empty.status_code == 400
    # owner deletes: file no longer served
    assert client.delete(f"/api/media/{mid}", headers=auth).status_code == 200
    assert client.get(url, headers=auth).status_code == 404
    assert client.get(f"/api/media/{mid}", headers=auth).status_code == 404


def _make_meeting_with_events(client, auth, template_id, texts):
    r = client.post("/api/meetings", headers=auth, json={"template_id": template_id})
    assert r.status_code in (200, 201), r.text
    mid = r.json()["id"]
    assert client.post(f"/api/meetings/{mid}/start", headers=auth).status_code == 200
    for i, text in enumerate(texts):
        rr = client.post(f"/api/meetings/{mid}/events", headers=auth, json={"content": text, "client_event_id": f"acc-{mid}-{i}", "payload": {"duration_ms": 3000}})
        assert rr.status_code == 200, rr.text
    return mid


def test_delete_meeting_cascades_to_nested_branches(client, auth):
    tpls = client.get("/api/templates", headers=auth).json()["items"]
    mid = _make_meeting_with_events(client, auth, tpls[0]["id"], ["我先说明本次目标。", "我的建议是先验证再排期。", "下一步由小王周三前完成验证。"])
    parent = client.get(f"/api/meetings/{mid}", headers=auth).json()
    target = parent["events"][-1]
    b1 = client.post(f"/api/meetings/{mid}/branches", headers=auth, json={"kind": "replay", "event_id": target["id"]})
    assert b1.status_code in (200, 201), b1.text
    branch1 = b1.json()
    assert branch1["events"], "replay branch should contain replayed events"
    b2 = client.post(f"/api/meetings/{branch1['id']}/branches", headers=auth, json={"kind": "replay", "event_id": branch1["events"][-1]["id"]})
    assert b2.status_code in (200, 201), b2.text
    branch2 = b2.json()
    assert branch2["parent_meeting_id"] == branch1["id"]
    # another user cannot delete
    other = _register(client, "deleter")
    assert client.delete(f"/api/meetings/{mid}", headers=other).status_code in (403, 404)
    # owner deletes source -> whole replay tree disappears, including nested branch
    d = client.delete(f"/api/meetings/{mid}", headers=auth)
    assert d.status_code == 200, d.text
    body = d.json()
    assert body["deleted"] is True and body["counts"]["branches"] == 2 and body["counts"]["meeting"] == 3
    for x in (mid, branch1["id"], branch2["id"]):
        assert client.get(f"/api/meetings/{x}", headers=auth).status_code == 404
    listed = [x["id"] for x in client.get("/api/meetings", headers=auth).json()["items"]]
    assert mid not in listed and branch1["id"] not in listed and branch2["id"] not in listed


def test_skip_is_idempotent_and_can_retry(client, auth):
    cat = client.get("/api/exercises/catalog", headers=auth).json()["items"]
    before = client.get("/api/growth", headers=auth).json()["evidence_count"]
    r = client.post("/api/exercises/start", headers=auth, json={"exercise_type": cat[0]["key"], "source_type": "hall", "answer": "我认为先确认目标，再拆解行动。"})
    assert r.status_code in (200, 201), r.text
    aid = r.json()["id"]
    # fresh attempt cannot be retried
    assert client.post(f"/api/exercises/{aid}/retry", headers=auth).status_code == 409
    s1 = client.post(f"/api/exercises/{aid}/skip", headers=auth)
    assert s1.status_code == 200, s1.text
    assert s1.json()["attempt"]["feedback"]["skipped"] is True and s1.json()["evidence_recorded"] is False
    s2 = client.post(f"/api/exercises/{aid}/skip", headers=auth)
    assert s2.status_code == 200 and s2.json()["attempt"]["id"] == aid
    after_skip = client.get("/api/growth", headers=auth).json()["evidence_count"]
    assert after_skip == before, "skipping must not create growth evidence"
    retry = client.post(f"/api/exercises/{aid}/retry", headers=auth)
    assert retry.status_code in (200, 201), retry.text
    assert retry.json()["retry_of_id"] == aid and retry.json()["id"] != aid


def test_cloud_prompt_uses_sanitized_role_view(client, auth, monkeypatch):
    import json as _json
    from app.routers import meetings as meetings_router
    created, content = _own_template(client, auth, "云端脱敏测试")
    tid = created["id"]
    secret = "TOP-SECRET-CLUE-" + uuid.uuid4().hex[:8]
    variants = content.get("variants") or [{}]
    role_id = content["roles"][0]["id"]
    variants[0]["private_clues"] = [{"id": "acc-clue-1", "owner_role": role_id, "text": secret, "disclosure_condition": "仅在玩家追问时披露"}]
    content["variants"] = variants
    content["evaluation"] = {"summary_checklist": secret}
    r = client.put(f"/api/templates/{tid}", headers=auth, json={"content": content, "change_note": "注入测试线索"})
    assert r.status_code == 200, r.text
    pub = client.post(f"/api/templates/{tid}/publish", headers=auth, json={})
    assert pub.status_code == 200, pub.text
    # public preview for another user must not expose hidden material
    other = _register(client, "previewer")
    prev = client.post(f"/api/templates/{tid}/preview", headers=other, json={"variant_key": variants[0].get("key", "A")})
    assert prev.status_code == 200, prev.text
    assert secret not in _json.dumps(prev.json(), ensure_ascii=False)

    captured = []

    class FakeCloud:
        name = "fake-cloud"
        model = "fake-model"

        def chat(self, messages):
            captured.append(messages)
            return "收到，请继续说明你的依据。"

    fake = FakeCloud()
    monkeypatch.setattr(meetings_router, "get_provider", lambda: fake)
    mid = _make_meeting_with_events(client, auth, tid, ["我先同步一下目标，希望大家对齐交付节奏。"])
    r = client.post(f"/api/meetings/{mid}/ai/reply", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["provider"] == "fake-cloud" and captured, r.text
    prompt = _json.dumps(captured[0], ensure_ascii=False)
    assert secret not in prompt, "hidden clue leaked into cloud prompt"
    # Sanitized views may keep empty placeholder keys, but no hidden value may appear.
    assert "TOP-SECRET-CLUE" not in prompt
    assert "我先同步一下目标" in prompt
    # clean up meeting and template
    assert client.delete(f"/api/meetings/{mid}", headers=auth).status_code == 200
