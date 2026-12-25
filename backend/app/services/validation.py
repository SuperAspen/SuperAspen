from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from ..models import MediaAsset


def merge_content(base: dict, incoming: dict | None = None, patch: dict | None = None) -> dict:
    content = copy.deepcopy(base or {})
    if incoming is not None:
        content = copy.deepcopy(incoming)
    for key, value in (patch or {}).items():
        if isinstance(value, dict) and isinstance(content.get(key), dict):
            content[key] = {**content[key], **value}
        else:
            content[key] = value
    return content


def validate_content(content: dict[str, Any], db: Session | None = None, owner_id: str | None = None, title: str = "") -> dict:
    errors: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    content = content or {}

    def err(field: str, message: str):
        errors.append({"field": field, "message": message})

    def warn(field: str, message: str):
        warnings.append({"field": field, "message": message})

    if not title and not str(content.get("title", "")).strip():
        err("title", "会议标题不能为空")
    if len(str(content.get("goal", ""))) < 5:
        err("goal", "会议目标需说明希望达成的结果（至少 5 个字）")
    if len(str(content.get("goal", ""))) > 500:
        err("goal", "会议目标不超过 500 字")
    agenda = content.get("agenda") or []
    if not isinstance(agenda, list) or len(agenda) == 0:
        err("agenda", "至少需要一个议程项")
    else:
        for i, item in enumerate(agenda):
            if not str(item.get("title", "")).strip():
                err(f"agenda[{i}].title", "议程标题不能为空")
            if len(str(item.get("title", ""))) > 60:
                err(f"agenda[{i}].title", "议程标题不超过 60 字")
            if len(str(item.get("description", ""))) > 300:
                err(f"agenda[{i}].description", "议程说明不超过 300 字")
    roles = content.get("roles") or []
    role_ids = [r.get("id") for r in roles if isinstance(r, dict)]
    if len(roles) < 2:
        err("roles", "至少需要主持人与一名 AI 参会者")
    if len(role_ids) != len(set(role_ids)):
        err("roles", "角色 ID 不能重复")
    for i, role in enumerate(roles):
        if not str(role.get("name", "")).strip():
            err(f"roles[{i}].name", "角色姓名不能为空")
        for field, limit in (("bio", 500), ("style", 500), ("constraints", 800), ("stance", 500), ("title", 80)):
            if len(str(role.get(field, ""))) > limit:
                err(f"roles[{i}].{field}", f"字段长度不能超过 {limit} 字")
        avatar = str(role.get("avatar", "") or "")
        if avatar.startswith("media:"):
            media_id = avatar.split(":", 1)[1]
            media = db.get(MediaAsset, media_id) if db else None
            if not media or media.deleted_at or (owner_id and media.owner_id != owner_id):
                warn(f"roles[{i}].avatar", "头像素材不可用，预览将使用姓名首字退化显示")
        elif avatar.startswith("https://"):
            # Remote URLs are metadata only; preview never assumes network availability.
            warn(f"roles[{i}].avatar", "使用远程头像时将尝试加载，失败会退化为姓名首字")
    if not any(r.get("seat") == "host" for r in roles) or not any(r.get("seat") in ("ai", "player") for r in roles):
        if roles:
            err("roles", "阵容需包含玩家席位、主持人与 AI 角色")
    facts = content.get("public_facts") or []
    if len(facts) == 0:
        err("public_facts", "至少需要一条公共事实或会议材料")
    for i, f in enumerate(facts):
        if not str(f.get("text", "")).strip():
            err(f"public_facts[{i}].text", "公共事实内容不能为空")
        if len(str(f.get("text", ""))) > 500:
            err(f"public_facts[{i}].text", "单条公共事实不超过 500 字")
    variants = content.get("variants") or []
    if len(variants) == 0:
        err("variants", "至少需要一个自洽事实变体")
    seen_keys: set[str] = set()
    for vi, variant in enumerate(variants):
        seen_clues: set[str] = set()
        key = str(variant.get("key", "")).strip()
        if not key:
            err(f"variants[{vi}].key", "变体标识不能为空")
        if key in seen_keys:
            err(f"variants[{vi}].key", "变体标识不能重复")
        seen_keys.add(key)
        vfacts = variant.get("public_facts") or []
        if len(vfacts) == 0:
            err(f"variants[{vi}].public_facts", "每个变体至少需要一条公共事实")
        for fi, f in enumerate(vfacts):
            if len(str(f.get("text", ""))) > 500:
                err(f"variants[{vi}].public_facts[{fi}].text", "单条公共事实不超过 500 字")
        clues = variant.get("private_clues") or []
        if len(clues) == 0:
            warn(f"variants[{vi}].private_clues", "缺少私有线索，该变体将只有公开信息")
        for ci, clue in enumerate(clues):
            cid = str(clue.get("id", "")).strip()
            prefix = f"variants[{vi}].private_clues[{ci}]"
            if not cid:
                err(f"{prefix}.id", "私有线索 ID 不能为空")
            if cid in seen_clues:
                err(f"{prefix}.id", "私有线索 ID 在同一模板内不能重复")
            seen_clues.add(cid)
            owner = clue.get("owner_role")
            if owner not in role_ids:
                err(f"{prefix}.owner_role", "私有线索的知情角色必须存在于阵容中")
            if len(str(clue.get("text", ""))) > 800:
                err(f"{prefix}.text", "私有线索不超过 800 字")
            if len(str(clue.get("text", "")).strip()) < 2:
                err(f"{prefix}.text", "私有线索内容不能为空")
            if not str(clue.get("disclosure_condition", "")).strip():
                err(f"{prefix}.disclosure_condition", "需要说明披露条件，避免角色无约束泄露")
            if len(str(clue.get("disclosure_condition", ""))) > 300:
                err(f"{prefix}.disclosure_condition", "披露条件不超过 300 字")
    focus = content.get("focus") or []
    for item in focus:
        if len(str(item)) > 40:
            err("focus", "训练关注点名称过长")
    if len(str(content.get("evaluation", {}).get("summary_checklist", ""))) > 1000:
        err("evaluation.summary_checklist", "评价参考内容过长")
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "summary": {"errors": len(errors), "warnings": len(warnings)},
    }


def sanitize_public(content: dict, role_id: str | None = None, variant_key: str | None = None, owner: bool = False) -> dict:
    """Strip hidden clues/evaluation references unless viewer owns them or plays that role."""
    c = copy.deepcopy(content or {})
    variants = c.get("variants") or []
    selected = variant_key or (variants[0].get("key") if variants else None)
    out_variants = []
    for v in variants:
        if v.get("key") != selected:
            out_variants.append({
                "key": v.get("key"), "label": v.get("label", ""), "summary": "选择该变体后查看公开材料" if not owner else v.get("summary", ""),
                "public_facts": [], "private_clues": [], "locked": True,
            })
            continue
        clues = []
        for clue in v.get("private_clues") or []:
            if owner or (role_id and clue.get("owner_role") == role_id):
                clues.append(clue)
        out_variants.append({**v, "private_clues": clues, "locked": False})
    c["variants"] = out_variants
    c["public_facts"] = c.get("public_facts") or []
    if selected:
        chosen = next((v for v in variants if v.get("key") == selected), None)
        if chosen:
            c["public_facts"] = chosen.get("public_facts") or c.get("public_facts") or []
            c["events"] = chosen.get("events") or c.get("events") or []
    if not owner:
        c.pop("private_clues", None)
        c.pop("evaluation", None)
        for role in c.get("roles", []):
            if role.get("id") != role_id:
                role.pop("knowledge", None)
    return c
