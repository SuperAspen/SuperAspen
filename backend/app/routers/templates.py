from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import CopyVersion, PersonalCopy, Template, TemplateRevision, User, VoiceBinding, VoiceProfile, VoiceProfileVersion
from ..schemas import CopyCreateIn, CopyUpdateIn, PublishIn, RevisionIn, TemplateIn
from ..services.validation import merge_content, sanitize_public, validate_content

router = APIRouter(tags=["templates"])


def _own(template: Template, user: User):
    if template.owner_id != user.id:
        raise HTTPException(403, "仅创建者可以修改该模板")


def revision_out(rev: TemplateRevision | None, include_content: bool = False) -> dict | None:
    if not rev:
        return None
    out = {
        "id": rev.id, "version": rev.version, "change_note": rev.change_note,
        "published": rev.published, "created_at": rev.created_at.isoformat(),
    }
    if include_content:
        out["content"] = rev.content
    return out


def template_out(t: Template, rev: TemplateRevision | None, *, full: bool = False, role_id: str | None = None, variant_key: str | None = None) -> dict:
    out = {
        "id": t.id, "slug": t.slug, "title": t.title, "category": t.category, "summary": t.summary,
        "cover": t.cover, "stage": t.stage, "owner_id": t.owner_id, "is_public": t.is_public,
        "current_revision_id": t.current_revision_id, "created_at": t.created_at.isoformat(),
        "updated_at": t.updated_at.isoformat(), "revision": revision_out(rev),
    }
    if rev:
        c = rev.content or {}
        out.update({
            "duration_min": c.get("duration_min", 30), "difficulty": c.get("difficulty", "标准"),
            "tags": c.get("tags", []), "goal": c.get("goal", ""),
            "roles": [
                {k: v for k, v in r.items() if k != "knowledge" or full}
                for r in c.get("roles", [])
            ],
            "variants": [{"key": v.get("key"), "label": v.get("label", ""), "summary": v.get("summary", "")} for v in c.get("variants", [])],
            "public_facts": c.get("public_facts", []), "focus": c.get("focus", []),
            "agenda": c.get("agenda", []), "scenario": c.get("scenario", ""), "rules": c.get("rules", []),
            "duration_min": c.get("duration_min", 30),
        })
        if full:
            out["content"] = sanitize_public(c, role_id=role_id, variant_key=variant_key, owner=True)
        else:
            out["preview"] = sanitize_public(c, role_id=role_id, variant_key=variant_key, owner=False)
    return out


def get_current_rev(db: Session, t: Template) -> TemplateRevision | None:
    if t.current_revision_id:
        return db.get(TemplateRevision, t.current_revision_id)
    return db.query(TemplateRevision).filter(TemplateRevision.template_id == t.id).order_by(TemplateRevision.version.desc()).first()


@router.get("/templates")
def list_templates(category: str | None = None, stage: int | None = None, q: str | None = None,
                   mine: bool = False, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = db.query(Template).filter(Template.is_public == True)  # noqa: E712
    if mine:
        query = db.query(Template).filter(Template.owner_id == user.id)
    if category:
        query = query.filter(Template.category == category)
    if stage is not None:
        query = query.filter(Template.stage == stage)
    rows = query.order_by(Template.created_at.desc()).all()
    items = []
    for t in rows:
        rev = get_current_rev(db, t)
        if q and t.is_public:
            hay = " ".join([t.title, t.summary, t.category, " ".join((rev.content or {}).get("tags", [])) if rev else ""]).lower()
            if q.lower() not in hay:
                continue
        items.append(template_out(t, rev))
    return {"items": items, "total": len(items)}


@router.get("/templates/meta")
def template_meta(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Template).filter(Template.is_public == True).all()  # noqa: E712
    cats = sorted({t.category for t in rows})
    return {"categories": cats, "stages": [{"key": 1, "label": "基础表达"}, {"key": 2, "label": "高压沟通"}, {"key": 3, "label": "复杂决策"}]}


@router.post("/templates")
def create_template(payload: TemplateIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    content = payload.content or {}
    content.setdefault("duration_min", 30)
    content.setdefault("difficulty", "标准")
    content.setdefault("tags", [])
    content.setdefault("agenda", [])
    content.setdefault("roles", [])
    content.setdefault("public_facts", [])
    content.setdefault("variants", [{"key": "A", "label": "默认", "summary": "", "public_facts": content.get("public_facts", []), "private_clues": [], "events": [], "ending": ""}])
    content.setdefault("rules", {})
    content.setdefault("focus", [])
    content.setdefault("evaluation", {})
    slug = f"user-{uuid.uuid4().hex[:12]}"
    t = Template(slug=slug, title=payload.title.strip(), category=payload.category, summary=payload.summary,
                 cover=payload.cover, stage=payload.stage, owner_id=user.id, is_public=False)
    db.add(t)
    db.flush()
    rev = TemplateRevision(template_id=t.id, version=1, content=content, change_note="初始版本", published=False, created_by=user.id)
    db.add(rev)
    db.flush()
    t.current_revision_id = rev.id
    db.commit()
    db.refresh(t)
    return template_out(t, rev, full=True)


@router.post("/templates/validate")
def validate_draft(payload: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    content = payload.get("content", payload)
    title = payload.get("title", "") if "content" in payload else ""
    return validate_content(content, db, user.id, title=title)


@router.get("/templates/{tid}")
def get_template(tid: str, role_id: str | None = None, variant_key: str | None = None,
                 user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    owner = t.owner_id == user.id
    if not t.is_public and not owner:
        raise HTTPException(404, "模板不存在或未公开")
    rev = get_current_rev(db, t)
    out = template_out(t, rev, full=owner, role_id=role_id, variant_key=variant_key)
    if not owner and rev:
        # Public viewers can only access public preview; clues require sanitized view via /preview.
        out.pop("preview", None)
    return out


@router.post("/templates/{tid}/preview")
def preview_template(tid: str, payload: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t or (not t.is_public and t.owner_id != user.id):
        raise HTTPException(404, "模板不存在")
    rev = get_current_rev(db, t)
    if not rev:
        raise HTTPException(404, "模板尚无版本")
    owner = t.owner_id == user.id
    return sanitize_public(rev.content, role_id=payload.get("role_id"), variant_key=payload.get("variant_key"), owner=owner)


@router.put("/templates/{tid}")
def revise_template(tid: str, payload: RevisionIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    _own(t, user)
    # Continue from the latest draft, not from the currently active/published
    # revision, otherwise repeated saves overwrite each other's pending edits.
    current = db.query(TemplateRevision).filter(TemplateRevision.template_id == t.id).order_by(TemplateRevision.version.desc()).first()
    current_content = current.content if current else {}
    content = merge_content(current_content, payload.content, payload.patch)
    draft_meta = dict(current_content.get("_draft_meta") or {})
    new_title = (payload.title or draft_meta.get("title") or t.title).strip()
    result = validate_content(content, db, user.id, title=new_title)
    if not result["valid"]:
        raise HTTPException(422, {"message": "模板校验未通过", "validation": result})
    # Metadata edits are drafts too: they become visible on the active template
    # only when this revision is published. Keep them with the revision so that
    # saving a draft never mutates what other users currently see.
    if payload.title is not None:
        draft_meta["title"] = new_title
    if payload.category is not None:
        draft_meta["category"] = payload.category
    if payload.summary is not None:
        draft_meta["summary"] = payload.summary
    if payload.cover is not None:
        draft_meta["cover"] = payload.cover
    if draft_meta:
        content = {**content, "_draft_meta": draft_meta}
    version = (current.version if current else 0) + 1
    rev = TemplateRevision(template_id=t.id, version=version, content=content, change_note=payload.change_note[:300] or "更新内容", published=False, created_by=user.id)
    db.add(rev)
    db.flush()
    db.commit()
    db.refresh(t)
    out = template_out(t, rev, full=True)
    out.update(draft_meta)
    return out


@router.post("/templates/{tid}/publish")
def publish_template(tid: str, payload: PublishIn | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    _own(t, user)
    rev = db.get(TemplateRevision, payload.revision_id) if payload and payload.revision_id else None
    if rev and rev.template_id != t.id:
        raise HTTPException(400, "版本不属于该模板")
    latest = db.query(TemplateRevision).filter(TemplateRevision.template_id == t.id).order_by(TemplateRevision.version.desc()).first()
    # The editor may send back the still-active revision id after saving a new
    # draft; in that case publish the pending draft instead of silently
    # republishing the old revision. Explicit historical ids still work.
    if not rev or (latest and rev.id == t.current_revision_id and latest.version > rev.version):
        rev = latest
    if not rev:
        rev = db.query(TemplateRevision).filter(TemplateRevision.template_id == t.id).order_by(TemplateRevision.version.desc()).first()
    if not rev:
        raise HTTPException(404, "暂无可发布版本")
    draft_title = ((rev.content or {}).get("_draft_meta") or {}).get("title") or t.title
    result = validate_content(rev.content, db, user.id, title=draft_title)
    if not result["valid"]:
        raise HTTPException(422, {"message": "模板校验未通过，无法发布", "validation": result})
    draft_meta = (rev.content or {}).get("_draft_meta") or {}
    for field in ("title", "category", "summary", "cover"):
        if field in draft_meta and draft_meta[field] is not None:
            setattr(t, field, draft_meta[field])
    if "_draft_meta" in (rev.content or {}):
        rev.content = {k: v for k, v in (rev.content or {}).items() if k != "_draft_meta"}
    rev.published = True
    t.current_revision_id = rev.id
    t.is_public = True
    t.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(t)
    return template_out(t, rev, full=True)


@router.get("/templates/{tid}/revisions")
def list_revisions(tid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    _own(t, user)
    revs = db.query(TemplateRevision).filter(TemplateRevision.template_id == tid).order_by(TemplateRevision.version.desc()).all()
    return {"items": [revision_out(r, include_content=True) for r in revs], "current_revision_id": t.current_revision_id}


# ---------------- personal copies ----------------
def copy_out(copy: PersonalCopy, *, include_content: bool = True) -> dict:
    out = {
        "id": copy.id, "owner_id": copy.owner_id, "template_id": copy.template_id,
        "base_revision_id": copy.base_revision_id, "title": copy.title, "version": copy.version,
        "created_at": copy.created_at.isoformat(), "updated_at": copy.updated_at.isoformat(),
        "is_copy": True,
    }
    if include_content:
        c = copy.content or {}
        out["content"] = c
        out["summary"] = c.get("summary", "")
        out["cover"] = c.get("cover", "forest")
        out["stage"] = c.get("stage", 1)
        out["category"] = c.get("category", "我的副本")
        out["duration_min"] = c.get("duration_min", 30)
        out["difficulty"] = c.get("difficulty", "标准")
        out["tags"] = c.get("tags", [])
        out["goal"] = c.get("goal", "")
        out["roles"] = c.get("roles", [])
        out["variants"] = [{"key": v.get("key"), "label": v.get("label", ""), "summary": v.get("summary", "")} for v in c.get("variants", [])]
        out["public_facts"] = c.get("public_facts", [])
        out["focus"] = c.get("focus", [])
    return out


def _own_copy(cid: str, user: User, db: Session) -> PersonalCopy:
    copy = db.get(PersonalCopy, cid)
    if not copy or copy.owner_id != user.id:
        raise HTTPException(404, "副本不存在")
    return copy


@router.post("/templates/{tid}/copies")
def create_copy(tid: str, payload: CopyCreateIn | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t or not t.is_public:
        raise HTTPException(404, "模板不存在")
    rev = None
    if payload and payload.base_revision_id:
        rev = db.get(TemplateRevision, payload.base_revision_id)
        if not rev or rev.template_id != t.id or not rev.published:
            raise HTTPException(400, "基线版本不可用")
    if not rev:
        rev = get_current_rev(db, t)
    if not rev:
        raise HTTPException(404, "模板尚无内容")
    content = dict(rev.content or {})
    content["source_title"] = t.title
    title = ((payload.title if payload else None) or f"{t.title} · 我的副本").strip()[:160]
    copy = PersonalCopy(owner_id=user.id, template_id=t.id, base_revision_id=rev.id, title=title, version=1, content=content)
    db.add(copy)
    db.flush()
    # Personal copy gets its own binding rows; later unpublish/revoke/rebind on
    # the source never reaches into another user's copy.
    for b in db.query(VoiceBinding).filter(VoiceBinding.scope == "template", VoiceBinding.target_id == t.id).all():
        prof = db.get(VoiceProfile, b.profile_id); ver = db.get(VoiceProfileVersion, b.version_id)
        if prof and ver and prof.active_version_id == ver.id and ver.status == "ready" and not prof.revoked_at and not prof.deleted_at:
            db.add(VoiceBinding(owner_id=user.id, scope="copy", target_id=copy.id, role_id=b.role_id, profile_id=prof.id, version_id=ver.id))
    db.add(CopyVersion(copy_id=copy.id, version=1, title=title, content=content))
    db.commit()
    db.refresh(copy)
    return copy_out(copy)


@router.get("/copies")
def list_copies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(PersonalCopy).filter(PersonalCopy.owner_id == user.id).order_by(PersonalCopy.updated_at.desc()).all()
    return {"items": [copy_out(c, include_content=False) for c in rows]}


@router.get("/copies/{cid}")
def get_copy(cid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return copy_out(_own_copy(cid, user, db))


@router.patch("/copies/{cid}")
def update_copy(cid: str, payload: CopyUpdateIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    copy = _own_copy(cid, user, db)
    content = merge_content(copy.content, payload.content, payload.patch)
    title = (payload.title or copy.title).strip()
    result = validate_content(content, db, user.id, title=title)
    if not result["valid"]:
        raise HTTPException(422, {"message": "副本校验未通过", "validation": result})
    copy.content = content
    copy.title = title
    copy.version += 1
    db.add(CopyVersion(copy_id=copy.id, version=copy.version, title=title, content=content))
    db.commit()
    db.refresh(copy)
    return copy_out(copy)


@router.get("/copies/{cid}/versions")
def list_copy_versions(cid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _own_copy(cid, user, db)
    rows = db.query(CopyVersion).filter(CopyVersion.copy_id == cid).order_by(CopyVersion.version.desc()).all()
    return {"items": [{"id": r.id, "version": r.version, "title": r.title, "content": r.content, "created_at": r.created_at.isoformat()} for r in rows]}


@router.post("/copies/{cid}/restore/{version}")
def restore_copy(cid: str, version: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    copy = _own_copy(cid, user, db)
    target = db.query(CopyVersion).filter(CopyVersion.copy_id == cid, CopyVersion.version == version).first()
    if not target:
        raise HTTPException(404, "历史版本不存在")
    copy.content = target.content
    copy.title = target.title
    copy.version += 1
    db.add(CopyVersion(copy_id=copy.id, version=copy.version, title=copy.title, content=copy.content))
    db.commit()
    db.refresh(copy)
    return copy_out(copy)


@router.delete("/copies/{cid}")
def delete_copy(cid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    copy = _own_copy(cid, user, db)
    db.query(VoiceBinding).filter(VoiceBinding.owner_id == user.id, VoiceBinding.scope == "copy", VoiceBinding.target_id == cid).delete(synchronize_session=False)
    db.query(CopyVersion).filter(CopyVersion.copy_id == cid).delete()
    db.delete(copy)
    db.commit()
    return {"deleted": True}


@router.post("/copies/{cid}/validate")
def validate_copy(cid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    copy = _own_copy(cid, user, db)
    return validate_content(copy.content, db, user.id, title=copy.title)
