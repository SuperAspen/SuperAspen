from __future__ import annotations

import json
import re
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import (
    Analysis, Consent, DeletionRecord, Event, ExerciseAttempt, GrowthEvidence, MediaAsset, Meeting, MeetingMember,
    MeetingRoleVoice, MicSegment, Participant, PersonalCopy, CopyVersion, Question, RoomFrame, RoomState, RoomTicket,
    SettingRule, SpeechAsset, SpeechCapture, SpeechTtsCache, Template, TemplateRevision, Turn, UsageRecord, User,
    VoiceBinding, VoiceCleanupJob, VoiceProfile, VoiceProfileVersion,
)
from ..schemas import ConsentIn, ExerciseIn, RulesIn
from .meetings import CAPABILITIES, _now, _own_meeting, _turns_for_analysis
from ..services import speech

router = APIRouter(tags=["growth"])

EXERCISES = {
    "clarity": {"label": "表达清晰", "title": "一句话说清你的观点", "desc": "先给结论，再给理由，告别绕圈子。", "minutes": 3},
    "structure": {"label": "逻辑结构", "title": "结论—理由—例子—回扣", "desc": "用四步法搭起一段有说服力的发言。", "minutes": 5},
    "listening": {"label": "倾听共情", "title": "先听懂，再回应", "desc": "复述对方的核心意思，让对方感到被听见。", "minutes": 4},
    "questioning": {"label": "提问洞察", "title": "问出一个好问题", "desc": "用开放式问题澄清事实、影响和下一步。", "minutes": 3},
    "influence": {"label": "说服影响", "title": "用事实推动一个请求", "desc": "事实 + 影响 + 明确请求。", "minutes": 5},
    "adaptability": {"label": "临场应变", "title": "被质疑时的 60 秒", "desc": "稳住，承认不确定，并给出下一步。", "minutes": 4},
    "pacing": {"label": "节奏掌控", "title": "40 秒电梯陈述", "desc": "把长发言压缩成重点分明的短表达。", "minutes": 3},
    "consensus": {"label": "共识推进", "title": "把分歧收束成行动", "desc": "总结共识与分歧，明确谁在何时做什么。", "minutes": 5},
}

DEFAULT_PROMPTS = {
    "clarity": "请用不超过 80 字，说清你的观点：先给结论，再给一条核心理由。主题：{topic}",
    "structure": "请用「结论—理由—例子—回扣」四步法，就「{topic}」组织一段 150 字以内的发言。",
    "listening": "对方说：「{topic}」请先用一句话复述他的核心意思，再表达你的回应或不同意见。",
    "questioning": "针对下面这段发言，提出一个能推动讨论走向结论的开放式问题：「{topic}」",
    "influence": "你要说服持不同意见的人接受「{topic}」。请用「事实—影响—请求」结构表达，不超过 150 字。",
    "adaptability": "讨论「{topic}」时，有人突然打断并质疑：「这个方案根本落不了地，你考虑过现实吗？」请用 60 秒回应。",
    "pacing": "请把下面这段发言压缩成 40 秒能讲完的版本（不超过 120 字），保留结论和关键依据：「{topic}」",
    "consensus": "围绕「{topic}」，会上出现了不同意见。请总结共识与分歧，并提出下一步由谁在何时完成什么（不超过 150 字）。",
}


def _default_topic(db: Session, user_id: str, capability: str) -> str:
    last = db.query(Meeting).filter(Meeting.owner_id == user_id, Meeting.status == "ended").order_by(Meeting.ended_at.desc()).first()
    if last:
        return f"{last.title}：如何在有限资源下推进下一步"
    return {
        "clarity": "为什么我们需要把客户反馈放在产品迭代的第一位",
        "structure": "是否应该在下季度上线新的客户成功计划",
        "listening": "我觉得这个新流程太复杂了，一线同事根本没有时间学。",
        "questioning": "我们下个月必须把交付周期缩短 20%，但目前还没有确定方案。",
        "influence": "在预算不增加的前提下投入自动化工具",
        "adaptability": "新客户成功计划",
        "pacing": "我们分析了最近三个月的续约数据，发现客户在首次使用后的两周内是否完成关键配置，和续约率高度相关。因此我建议把入职引导前置到签约当天，并由客户成功团队在第七天做一次回访，同时把常见问题整理成清单，降低一线同事的重复答疑成本。",
        "consensus": "有人主张优先降价保份额，有人认为应该维持价格、加大服务投入。",
    }[capability]


def attempt_out(a: ExerciseAttempt) -> dict:
    return {
        "id": a.id, "exercise_type": a.exercise_type, "source_type": a.source_type,
        "source_meeting_id": a.source_meeting_id, "source_event_id": a.source_event_id,
        "prompt": a.prompt, "context": a.context or {}, "answer": a.answer, "feedback": a.feedback or {},
        "quality_rating": a.quality_rating, "retry_of_id": a.retry_of_id, "created_at": a.created_at.isoformat(),
        "retry_count": (a.context or {}).get("retry_count", 0),
    }


@router.get("/exercises/catalog")
def exercise_catalog(user: User = Depends(get_current_user)):
    return {"items": [{"key": k, **v} for k, v in EXERCISES.items()]}


@router.post("/exercises/start")
def start_exercise(payload: ExerciseIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.exercise_type not in EXERCISES:
        raise HTTPException(400, "未知的专项练习类型")
    topic = ""
    source_meeting_id = payload.source_meeting_id
    source_event_id = payload.source_event_id
    if payload.source_meeting_id:
        m = _own_meeting(payload.source_meeting_id, user, db)
        if payload.source_event_id:
            ev = db.get(Event, payload.source_event_id)
            if ev and ev.meeting_id == m.id and ev.content:
                topic = ev.content
        if not topic:
            player_ev = db.query(Event).filter(Event.meeting_id == m.id, Event.actor == m.role_id, Event.type == "utterance").order_by(Event.seq.asc()).first()
            topic = player_ev.content if player_ev else ""
        if not topic:
            topic = m.title
        topic = topic[:420]
    if not topic:
        topic = str((payload.context or {}).get("topic") or "").strip() or _default_topic(db, user.id, payload.exercise_type)
    prompt = DEFAULT_PROMPTS[payload.exercise_type].format(topic=topic)
    context = {**(payload.context or {}), "topic": topic, "retry_count": 0}
    attempt = ExerciseAttempt(
        owner_id=user.id, exercise_type=payload.exercise_type, source_type=payload.source_type or "hall",
        source_meeting_id=source_meeting_id, source_event_id=source_event_id, prompt=prompt, context=context,
        answer="", feedback={}, retry_of_id=payload.retry_of_id,
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt_out(attempt)


def _contains_any(text: str, words: tuple[str, ...] | list[str]) -> bool:
    return any(w in text for w in words)


def grade_answer(kind: str, text: str, context: dict) -> dict:
    text = (text or "").strip()
    n = len(text)
    strengths: list[str] = []
    improvements: list[str] = []
    missing: list[str] = []
    base = 48
    if n < 8:
        return {"score": 28, "passed": False, "strengths": [], "improvements": ["回答过短，尚未形成可评价的完整表达。"],
                "missing": ["完整表达"], "advice": "先写出至少一句完整的话：结论 + 一条理由。", "provider": "local", "rubric_complete": False}
    if 20 <= n <= 260:
        base += 8; strengths.append("篇幅适中，便于对方快速理解。")
    elif n > 420:
        base -= 8; improvements.append("内容偏长，试着删去重复表述，把结论放在最前面。")
    elif n < 20:
        base -= 6; improvements.append("表达略短，可以补充一条理由或具体例子。")
    hit = 0
    total = 3
    if kind == "clarity":
        first = re.split(r"[。！？!?；;\n]", text)[0]
        if len(first) <= 45:
            hit += 1; base += 12; strengths.append("开头较短，结论意识清晰。")
        else:
            missing.append("一句话结论"); improvements.append("第一句超过 45 字，试着把结论压缩成一句话。")
        if _contains_any(text, ("因为", "由于", "所以", "依据", "基于", "理由")):
            hit += 1; base += 12; strengths.append("给出了理由，而不只是表态。")
        else:
            missing.append("核心理由"); improvements.append("补上「因为…」一条最关键的理由。")
        if _contains_any(text, ("建议", "我认为", "核心是", "关键是", "结论是", "我的观点", "应该")):
            hit += 1; base += 10; strengths.append("立场明确，听得出你希望推动什么。")
        else:
            missing.append("明确主张"); improvements.append("直接说出你的主张，少用「可能、大概」。")
        advice = "套用句式：「我的结论是……。因为……，所以我建议……。」"
    elif kind == "structure":
        if len(re.split(r"[。！？!?；;\n]", text)[0]) <= 55:
            hit += 1; base += 8; strengths.append("开门见山给出结论。")
        else:
            missing.append("开篇结论"); improvements.append("先用一句话给结论，再展开。")
        if _contains_any(text, ("因为", "由于", "理由", "原因", "一方面", "首先")):
            hit += 1; base += 10; strengths.append("理由与结论之间有因果连接。")
        else:
            missing.append("理由层"); improvements.append("增加「因为/首先」，说明结论的依据。")
        if _contains_any(text, ("例如", "比如", "举例", "以…为例", "拿", "上周", "最近", "数据显示", "案例")) or any(ch.isdigit() for ch in text):
            hit += 1; base += 10; strengths.append("出现了具体例子或事实。")
        else:
            missing.append("例子层"); improvements.append("加一个具体到能被看见的例子。")
        if _contains_any(text, ("因此", "所以", "总之", "回到", "最终", "回到我们", "这就是", "综上")):
            base += 6; strengths.append("有回扣意识。")
        else:
            improvements.append("结尾用「所以/因此」回扣你的结论。")
        advice = "按「结论（1 句）→ 理由（1–2 句）→ 例子（1 个具体事实）→ 所以（回扣）」重写一遍。"
    elif kind == "listening":
        if _contains_any(text, ("你的意思是", "你刚才", "听起来", "我理解", "你是说", "你担心", "你提到")):
            hit += 1; base += 12; strengths.append("先复述对方，让对话有了确认感。")
        else:
            missing.append("复述对方"); improvements.append("开头先用一句话复述对方的核心意思。")
        if _contains_any(text, ("理解", "担心", "感受", "在意", "放心", "辛苦", "确实", "可以理解", "认同你")):
            hit += 1; base += 10; strengths.append("回应了对方的感受或顾虑。")
        else:
            missing.append("共情回应"); improvements.append("点出对方的感受或顾虑，例如「你担心同事没时间学」。")
        if _contains_any(text, ("同时", "但是", "不过", "我补充", "我的建议", "我建议", "我们可以", "我想补充")):
            hit += 1; base += 10; strengths.append("在承接之后给出了自己的建设性补充。")
        else:
            missing.append("建设性回应"); improvements.append("承接之后补一句你的建议，避免只安慰不推进。")
        advice = "用「我听到你说……，你担心……；同时我建议……，这样能……。」"
    elif kind == "questioning":
        if "？" in text or "?" in text:
            hit += 1; base += 10; strengths.append("使用了问句，把表达变成探索。")
        else:
            missing.append("问句"); improvements.append("把陈述改成一个明确的问句。")
        if _contains_any(text, ("为什么", "如何", "怎样", "什么", "哪一", "哪些", "能否", "是否", "怎么")):
            hit += 1; base += 10; strengths.append("问题开放，能引导对方展开。")
        else:
            missing.append("开放式提问词"); improvements.append("使用「如何/为什么/哪些」等开放式提问词。")
        if _contains_any(text, ("事实", "依据", "数据", "怎样", "如何", "下一步", "风险", "目标", "具体", "比如", "谁", "什么时候", "影响")):
            hit += 1; base += 10; strengths.append("问题指向事实、影响或行动，不只停留在感受层面。")
        else:
            missing.append("具体方向"); improvements.append("把问题落到「具体怎么做/谁来做/何时完成」。")
        advice = "尝试问：「关于……，目前的依据是什么？如果……，会有什么影响？下一步你建议谁在何时验证？」"
    elif kind == "influence":
        if _contains_any(text, ("数据", "根据", "事实", "报告", "例如", "案例", "调研", "因为")) or any(ch.isdigit() for ch in text):
            hit += 1; base += 11; strengths.append("用事实或数据建立可信度。")
        else:
            missing.append("事实依据"); improvements.append("加入一个具体事实、数字或案例。")
        if _contains_any(text, ("所以", "因此", "意味着", "影响", "会导致", "带来", "结果", "从而")):
            hit += 1; base += 10; strengths.append("说明了这件事为什么重要。")
        else:
            missing.append("影响"); improvements.append("说明影响：如果做了/不做，会发生什么。")
        if _contains_any(text, ("希望", "建议", "请", "需要你", "是否同意", "请求", "支持", "能不能", "请支持")):
            hit += 1; base += 12; strengths.append("提出了明确的请求，而不只是信息分享。")
        else:
            missing.append("明确请求"); improvements.append("结尾明确说出你希望对方做什么决定。")
        advice = "用「事实：……；所以这意味着……；因此我建议……，希望您能……。」"
    elif kind == "adaptability":
        if _contains_any(text, ("理解", "认同", "你说得对", "有道理", "这个担心", "确实")):
            hit += 1; base += 9; strengths.append("先接住质疑，没有立刻对抗。")
        else:
            missing.append("承接质疑"); improvements.append("开头先承认对方担心中的合理部分。")
        if _contains_any(text, ("具体", "首先", "我会", "我们可以", "验证", "试点", "分阶段", "第一步", "计划", "下一步")):
            hit += 1; base += 11; strengths.append("给出了可执行的应对方案。")
        else:
            missing.append("应对方案"); improvements.append("给出一到两个具体动作，例如先小范围试点。")
        if _contains_any(text, ("如果", "效果", "不理想", "风险", "评估", "时间", "节点", "负责人", "再决定")) or any(ch.isdigit() for ch in text):
            hit += 1; base += 10; strengths.append("给出条件或验证节点，显得务实。")
        else:
            missing.append("验证节点"); improvements.append("补一个验证节点：「如果…，我们就…」。")
        if n > 300:
            base -= 4; improvements.append("回应可以更短，被质疑时先给重点。")
        advice = "稳住 + 承认 + 方案 + 验证：「你担心的落地问题确实存在。我们可以先用两周在小范围试点，达到……指标再推广；如果达不到，就……。」"
    elif kind == "pacing":
        if n <= 140:
            hit += 1; base += 14; strengths.append("长度控制到位，适合 40 秒内讲完。")
        else:
            missing.append("时长控制"); improvements.append(f"当前约 {n} 字偏长，压缩到 120 字左右。")
        sentences = [s for s in re.split(r"[。！？!?；;\n]", text) if s.strip()]
        if 1 <= len(sentences) <= 3:
            hit += 1; base += 10; strengths.append("句数精简，层次清楚。")
        else:
            missing.append("精简句数"); improvements.append("控制在 2–3 句，每句只承担一个功能。")
        if _contains_any(text, ("我建议", "核心", "关键是", "结论", "因此", "所以", "建议")):
            hit += 1; base += 10; strengths.append("保留了核心结论。")
        else:
            missing.append("核心结论"); improvements.append("保留最核心的结论或建议，删掉背景铺陈。")
        advice = "压缩公式：结论 1 句 + 一条关键依据 1 句 + 明确请求 1 句，删掉次要数据和重复形容。"
    else:  # consensus
        if _contains_any(text, ("共识", "一致", "都认同", "共同", "同意的是")):
            hit += 1; base += 10; strengths.append("明确提炼了共识。")
        else:
            missing.append("共识"); improvements.append("先说出大家已经一致的部分。")
        if _contains_any(text, ("分歧", "不同意见", "争议", "矛盾", "保留", "还在讨论", "未定", "尚未")):
            hit += 1; base += 10; strengths.append("没有掩盖分歧，如实呈现。")
        else:
            missing.append("分歧"); improvements.append("如实列出尚未一致的点。")
        if _contains_any(text, ("负责", "下一步", "之前", "截止", "周内", "时间", "完成", "行动", "由", "明天", "下周")):
            hit += 1; base += 12; strengths.append("把讨论落到了行动项。")
        else:
            missing.append("行动项（谁/何时/做什么）"); improvements.append("明确说出负责人、截止时间和交付物。")
        if n > 400:
            base -= 4; improvements.append("总结偏长，尝试用三点概括。")
        advice = "用三句话：「已达成的共识是……；仍待解决的分歧是……；下一步由___在___前完成___。」"
    score = max(30, min(96, round(base + (hit - total) * 4)))
    passed = hit >= 2 and n >= 12
    if passed and score < 55:
        score = 55
    rating = 3 if score >= 85 else (2 if score >= 70 else (1 if passed else 0))
    return {"score": int(score), "rating": rating, "passed": passed, "rubric_complete": hit >= 2,
            "strengths": strengths, "improvements": improvements, "missing": missing, "advice": advice,
            "provider": "local", "note": "本地规则评分仅用于即时反馈，不代表云端模型评估。"}


def _own_attempt(aid: str, user: User, db: Session) -> ExerciseAttempt:
    a = db.get(ExerciseAttempt, aid)
    if not a or a.owner_id != user.id:
        raise HTTPException(404, "练习记录不存在")
    return a


@router.post("/exercises/{aid}/submit")
def submit_exercise(aid: str, payload: dict, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _own_attempt(aid, user, db)
    if a.answer:
        raise HTTPException(409, "该次练习已提交，请创建重练")
    answer = (payload.get("answer") or "").strip()
    if not answer:
        raise HTTPException(400, "请先写下你的回答")
    if len(answer) > 3000:
        raise HTTPException(400, "回答不超过 3000 字")
    feedback = grade_answer(a.exercise_type, answer, a.context or {})
    a.answer = answer
    a.feedback = feedback
    a.quality_rating = feedback.get("rating")
    db.add(UsageRecord(owner_id=user.id, kind="exercise_feedback", provider="local", model="rubric-v1",
                       quantity=len(answer), unit="chars", billable=False, detail={"exercise_type": a.exercise_type}))
    if feedback["passed"] and feedback["score"] >= 70:
        existing = db.query(GrowthEvidence).filter(GrowthEvidence.source_type == "exercise", GrowthEvidence.source_id == a.id).first()
        if not existing:
            db.add(GrowthEvidence(owner_id=user.id, capability=a.exercise_type, score=float(feedback["score"]), source_type="exercise",
                                  source_id=a.id, excerpt=answer[:300], familiarity=str((a.context or {}).get("familiarity", "new")),
                                  guidance="autonomous", role_id="", detail={"label": EXERCISES[a.exercise_type]["label"], "title": EXERCISES[a.exercise_type]["title"],
                                                                               "reading": feedback.get("strengths", [])[:2], "retry_of_id": a.retry_of_id}))
    db.commit()
    db.refresh(a)
    return {"attempt": attempt_out(a), "evidence_recorded": bool(feedback["passed"] and feedback["score"] >= 70)}


@router.post("/exercises/{aid}/skip")
def skip_exercise(aid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = _own_attempt(aid, user, db)
    if a.answer:
        raise HTTPException(409, "已提交的练习不能跳过")
    if (a.feedback or {}).get("skipped"):
        return {"attempt": attempt_out(a), "evidence_recorded": False}
    a.feedback = {"score": 0, "passed": False, "skipped": True, "note": "你跳过了本次练习，跳过不计入能力证据。"}
    a.quality_rating = 0
    db.commit()
    return {"attempt": attempt_out(a), "evidence_recorded": False}


@router.post("/exercises/{aid}/retry")
def retry_exercise(aid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    old = _own_attempt(aid, user, db)
    if not old.answer and not (old.feedback or {}).get("skipped"):
        raise HTTPException(409, "请先提交或跳过当前练习，再开始重练")
    retries = db.query(func.count(ExerciseAttempt.id)).filter(ExerciseAttempt.retry_of_id == (old.retry_of_id or old.id), ExerciseAttempt.owner_id == user.id).scalar() or 0
    context = {**(old.context or {}), "retry_count": retries + 1, "previous_feedback": old.feedback or {}, "previous_answer": old.answer}
    new = ExerciseAttempt(owner_id=user.id, exercise_type=old.exercise_type, source_type=old.source_type,
                          source_meeting_id=old.source_meeting_id, source_event_id=old.source_event_id, prompt=old.prompt,
                          context=context, answer="", feedback={}, retry_of_id=old.retry_of_id or old.id)
    db.add(new)
    db.commit()
    db.refresh(new)
    return attempt_out(new)


@router.get("/exercises/attempts")
def list_attempts(limit: int = 50, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(ExerciseAttempt).filter(ExerciseAttempt.owner_id == user.id).order_by(ExerciseAttempt.created_at.desc()).limit(min(limit, 200)).all()
    return {"items": [attempt_out(a) for a in rows]}


@router.get("/exercises/{aid}")
def get_attempt(aid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return attempt_out(_own_attempt(aid, user, db))


@router.get("/growth")
def growth_dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    all_ev = db.query(GrowthEvidence).filter(GrowthEvidence.owner_id == user.id).order_by(GrowthEvidence.created_at.asc()).all()
    by_cap: dict[str, list[GrowthEvidence]] = {}
    for e in all_ev:
        by_cap.setdefault(e.capability, []).append(e)
    capabilities = []
    for key, label in CAPABILITIES:
        evs = by_cap.get(key, [])
        recent = evs[-6:]
        score = round(sum(e.score for e in recent) / len(recent), 1) if recent else None
        prev = evs[-12:-6]
        prev_score = round(sum(e.score for e in prev) / len(prev), 1) if prev else None
        delta = round(score - prev_score, 1) if score is not None and prev_score is not None else None
        capabilities.append({"key": key, "label": label, "score": score, "delta": delta, "sample_count": len(evs),
                             "latest": evs[-1].created_at.isoformat() if evs else None,
                             "recent_scores": [round(e.score, 1) for e in recent],
                             "top_evidence": [evidence_out(e) for e in reversed(evs)][:3]})
    scored = [c for c in capabilities if c["score"] is not None]
    overall = round(sum(c["score"] for c in scored) / len(scored), 1) if scored else None
    ranked = sorted([c for c in capabilities if c["score"] is not None], key=lambda c: c["score"], reverse=True)
    return {
        "overall": overall, "evidence_count": len(all_ev), "capabilities": capabilities,
        "strength": ranked[0]["key"] if ranked else None, "weakest": ranked[-1]["key"] if ranked else None,
        "has_data": len(scored) > 0,
        "notice": "能力画像只来自已确认有效、未撤回的高质量练习与复盘证据，分数仅用于观察自己的变化。" if all_ev else "完成一场会议并生成复盘，或完成一次高质量专项练习后，这里会出现你的成长记录。",
        "recent": [evidence_out(e) for e in reversed(all_ev)][:12],
    }


def evidence_out(e: GrowthEvidence) -> dict:
    return {"id": e.id, "capability": e.capability, "score": e.score, "source_type": e.source_type, "source_id": e.source_id,
            "excerpt": e.excerpt, "detail": e.detail or {}, "created_at": e.created_at.isoformat()}


@router.get("/growth/evidence")
def growth_evidence(capability: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(GrowthEvidence).filter(GrowthEvidence.owner_id == user.id)
    if capability:
        q = q.filter(GrowthEvidence.capability == capability)
    rows = q.order_by(GrowthEvidence.created_at.desc()).limit(100).all()
    return {"items": [evidence_out(e) for e in rows]}


# ---------------- export ----------------
def _export_payload(m: Meeting, db: Session, user: User) -> dict:
    parts = db.query(Participant).filter(Participant.meeting_id == m.id).all()
    events = db.query(Event).filter(Event.meeting_id == m.id).order_by(Event.seq.asc()).all()
    turns = db.query(Turn).filter(Turn.meeting_id == m.id).order_by(Turn.turn_no.asc()).all()
    analyses = db.query(Analysis).filter(Analysis.meeting_id == m.id, Analysis.owner_id == user.id, Analysis.status == "valid").order_by(Analysis.created_at.asc()).all()
    assets = db.query(SpeechAsset).filter(SpeechAsset.meeting_id == m.id, SpeechAsset.owner_id == user.id).all()
    return {
        "exported_at": _now().isoformat(), "format": "superaspen.meeting.v1",
        "meeting": {"id": m.id, "title": m.title, "status": m.status, "stage": m.stage, "role_id": m.role_id,
                    "variant_key": m.variant_key, "config_hash": m.config_hash, "source_type": m.source_type,
                    "parent_meeting_id": m.parent_meeting_id, "branch_kind": m.branch_kind,
                    "created_at": m.created_at.isoformat(), "ended_at": m.ended_at.isoformat() if m.ended_at else None},
        "config_snapshot": m.config_snapshot,
        "participants": [{"role_id": p.role_id, "name": p.name, "seat": p.seat, "title": p.title} for p in parts],
        "events": [{"seq": e.seq, "type": e.type, "actor": e.actor, "actor_name": e.actor_name, "content": e.content, "payload": e.payload, "created_at": e.created_at.isoformat()} for e in events],
        "analyses": [{"kind": a.kind, "version": a.version, "status": a.status, "report": a.report} for a in analyses],
        "voice": {
            "bindings": [{"role_id": b.role_id, "version_id": b.voice_profile_version_id, "provider": b.provider, "model": b.model, "voice_ref": b.voice_ref}
                         for b in db.query(MeetingRoleVoice).filter(MeetingRoleVoice.meeting_id == m.id).all()],
            "speech_assets": [{"id": a.id, "kind": a.kind, "turn_id": a.turn_id, "event_id": a.event_id, "status": a.status, "mime": a.mime, "size": a.size, "duration_ms": a.duration_ms, "provider": a.provider, "model": a.model, "deleted_at": a.deleted_at.isoformat() if a.deleted_at else None} for a in assets],
            "mic_segments": [{"capture_id": s.capture_id, "segment_index": s.segment_index, "user_id": s.user_id, "turn_id": s.turn_id, "event_id": s.event_id, "text": s.text, "duration_ms": s.duration_ms, "provider": s.provider, "model": s.model} for s in db.query(MicSegment).filter(MicSegment.meeting_id == m.id).order_by(MicSegment.created_at.asc()).all()],
            "usage": [{"kind": u.kind, "quantity": u.quantity, "unit": u.unit, "provider": u.provider, "model": u.model, "detail": u.detail, "created_at": u.created_at.isoformat()} for u in db.query(UsageRecord).filter(UsageRecord.meeting_id == m.id, UsageRecord.kind.in_(["tts", "tts_cache_hit", "asr_stream", "playback", "voice_playback"])).order_by(UsageRecord.created_at.asc()).all()],
        },
    }


def _export_markdown(d: dict) -> str:
    m = d["meeting"]
    lines = [f"# {m['title']}", "", f"- 状态：{m['status']}", f"- 会议 ID：{m['id']}", f"- 配置指纹：{m['config_hash']}", f"- 导出时间：{d['exported_at']}", ""]
    lines += ["## 会议记录", ""]
    for e in d["events"]:
        if e["type"] in ("utterance", "ai_utterance", "question_answer"):
            lines.append(f"- **{e['actor_name']}**（{e['type']}）：{e['content']}")
        elif e["type"] in ("ai_interrupted", "system"):
            lines.append(f"- _[系统/事件] {e['content'] or e['type']}_")
    for a in d["analyses"]:
        r = a["report"]
        if a["kind"] == "summary":
            lines += ["", "## 会议总结", "", f"**目标**：{r.get('goal', '')}", "", "**已记录的共识（草稿）**"]
            lines += [f"- {x}" for x in r.get("consensus", [])]
            lines += ["", "**记录的分歧**"] + [f"- {x}" for x in r.get("disagreements", [])]
            lines += ["", "**待确认事项**"] + [f"- {x}" for x in r.get("unconfirmed", [])]
            lines += ["", "**下一步**"] + [f"- {x}" for x in r.get("next_steps", [])]
        elif a["kind"] == "review":
            lines += ["", "## 表达复盘", "", f"**综合分**：{r.get('overall_score')}（{r.get('invalid_note', '')}）", ""]
            lines += ["| 维度 | 分数 | 观察 | 建议 |", "|---|---|---|---|"]
            for dim in r.get("dimensions", []):
                lines.append(f"| {dim.get('label')} | {dim.get('score')} | {dim.get('summary', '')} | {dim.get('advice', '')} |")
            lines += ["", "**亮点**"] + [f"- {h.get('quote', '')}（{h.get('reason', '')}）" for h in r.get("highlights", [])]
            lines += ["", "**练习计划**"] + [f"- {p.get('title')}：{p.get('action')}" for p in r.get("practice_plan", [])]
    return "\n".join(lines) + "\n"


@router.get("/meetings/{mid}/export")
def export_meeting(mid: str, format: str = "json", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    d = _export_payload(m, db, user)
    safe = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", m.title).strip("_")[:40] or "meeting"
    from urllib.parse import quote
    safe = quote(safe)
    if format == "md":
        return PlainTextResponse(_export_markdown(d), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe}.md"})
    if format == "txt":
        return PlainTextResponse(_export_markdown(d), media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe}.txt"})
    if format != "json":
        raise HTTPException(400, "仅支持 json、md、txt 导出")
    return JSONResponse(d, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe}.json"})


def _purge_voice_meetings(db: Session, ids: list[str]) -> None:
    for a in db.query(SpeechAsset).filter(SpeechAsset.meeting_id.in_(ids)).all():
        if a.storage_key:
            try: (settings.tts_cache_dir / a.storage_key).unlink(missing_ok=True)
            except OSError: pass
    for c in db.query(SpeechTtsCache).filter(SpeechTtsCache.meeting_id.in_(ids)).all():
        try: (settings.tts_cache_dir / c.storage_key).unlink(missing_ok=True)
        except OSError: pass
    for model in (SpeechTtsCache, SpeechAsset, SpeechCapture, MicSegment, MeetingRoleVoice,
                  RoomTicket, RoomFrame, RoomState, MeetingMember):
        db.query(model).filter(model.meeting_id.in_(ids)).delete(synchronize_session=False)
    db.query(VoiceBinding).filter(VoiceBinding.scope == "meeting", VoiceBinding.target_id.in_(ids)).delete(synchronize_session=False)


@router.delete("/meetings/{mid}")
def delete_meeting(mid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = _own_meeting(mid, user, db)
    # Deleting a source meeting cascades to every branch derived from it, including
    # nested replay branches, together with their analyses and growth evidence.
    all_ids = [m.id]
    frontier = [m.id]
    while frontier:
        children = db.query(Meeting.id).filter(
            Meeting.owner_id == user.id, Meeting.parent_meeting_id.in_(frontier)
        ).all()
        frontier = [c[0] for c in children if c[0] not in all_ids]
        all_ids.extend(frontier)
    counts = {"meeting": len(all_ids), "branches": len(all_ids) - 1}
    analyses = db.query(Analysis).filter(Analysis.meeting_id.in_(all_ids)).all()
    ids = [a.id for a in analyses]
    _purge_voice_meetings(db, all_ids)
    if ids:
        db.query(GrowthEvidence).filter(GrowthEvidence.source_type == "meeting_review", GrowthEvidence.source_id.in_(ids)).delete(synchronize_session=False)
    for model in (Event, Turn, Question, Analysis, Participant):
        counts[model.__name__.lower()] = db.query(model).filter(model.meeting_id.in_(all_ids)).delete(synchronize_session=False)
    db.query(UsageRecord).filter(UsageRecord.meeting_id.in_(all_ids)).update({UsageRecord.meeting_id: None}, synchronize_session=False)
    db.query(Meeting).filter(Meeting.id.in_(all_ids)).delete(synchronize_session=False)
    rec = DeletionRecord(owner_id=user.id, scope="meeting", target_id=mid, status="completed",
                         detail={"title": m.title, "counts": counts, "deleted_meeting_ids": all_ids})
    db.add(rec)
    db.commit()
    return {"deleted": True, "scope": "meeting", "target_id": mid, "counts": counts}


# ---------------- consent, rules, usage, account ----------------
def _consent(user_id: str, db: Session) -> Consent:
    c = db.get(Consent, user_id)
    if not c:
        c = Consent(user_id=user_id)
        db.add(c)
        db.flush()
    return c


def consent_out(c: Consent) -> dict:
    return {"allow_recording": c.allow_recording, "save_player_voice": c.save_player_voice, "accepted_at": c.accepted_at.isoformat() if c.accepted_at else None, "version": c.version}


@router.get("/consent")
def get_consent(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return consent_out(_consent(user.id, db))


@router.put("/consent")
def set_consent(payload: ConsentIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    c = _consent(user.id, db)
    c.allow_recording = bool(payload.allow_recording)
    c.save_player_voice = bool(payload.save_player_voice)
    c.accepted_at = _now() if (c.allow_recording or c.save_player_voice) else c.accepted_at
    db.commit()
    return consent_out(c)


DEFAULT_RULES = {"difficulty": "standard", "pressure": "realistic", "understanding_frequency": "standard",
                 "coaching_guidance": "autonomous", "auto_questions": True, "retention_audio_days": 30}


@router.get("/rules")
def get_rules(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.get(SettingRule, f"rules:{user.id}")
    return {**DEFAULT_RULES, **((r.value if r else {}) or {}), "persisted": bool(r)}


@router.put("/rules")
def set_rules(payload: RulesIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    allowed = list(DEFAULT_RULES.keys())
    value = {**DEFAULT_RULES, **(payload.model_dump() if hasattr(payload, "model_dump") else payload.dict())}
    value = {k: value.get(k) for k in allowed}
    if value["difficulty"] not in ("gentle", "standard", "hard"):
        raise HTTPException(400, "invalid difficulty")
    if value["pressure"] not in ("gentle", "realistic", "high"):
        raise HTTPException(400, "invalid pressure")
    if value["understanding_frequency"] not in ("low", "standard", "high"):
        raise HTTPException(400, "invalid understanding_frequency")
    if value["coaching_guidance"] not in ("autonomous", "guided", "silent"):
        raise HTTPException(400, "invalid coaching_guidance")
    if not (1 <= int(value["retention_audio_days"]) <= 365):
        raise HTTPException(400, "音频保留天数需在 1–365 之间")
    r = db.get(SettingRule, f"rules:{user.id}")
    if not r:
        r = SettingRule(key=f"rules:{user.id}", value=value)
        db.add(r)
    else:
        r.value = value
    db.commit()
    return {**value, "persisted": True}


@router.get("/usage")
def get_usage(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(UsageRecord).filter(UsageRecord.owner_id == user.id).order_by(UsageRecord.created_at.desc()).limit(200).all()
    agg: dict[str, dict] = {}
    for r in rows:
        a = agg.setdefault(r.kind, {"kind": r.kind, "quantity": 0, "unit": r.unit, "calls": 0, "billable_calls": 0, "estimated_cost": 0.0})
        a["quantity"] += r.quantity
        a["calls"] += 1
        a["billable_calls"] += 1 if r.billable else 0
        a["estimated_cost"] += r.estimated_cost
    return {"summary": list(agg.values()), "items": [{"id": r.id, "meeting_id": r.meeting_id, "kind": r.kind, "provider": r.provider, "model": r.model,
             "quantity": r.quantity, "unit": r.unit, "billable": r.billable, "estimated_cost": r.estimated_cost, "created_at": r.created_at.isoformat()} for r in rows[:60]],
            "provider_mode": settings.provider, "note": "本地模式不产生云端计费；仅真实启用的云端调用会记录为计费。"}


@router.post("/account/cleanup-audio")
def cleanup_audio(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.get(SettingRule, f"rules:{user.id}")
    days = int(((r.value if r else {}) or {}).get("retention_audio_days", 30))
    cutoff = _now() - timedelta(days=days)
    rows = db.query(MediaAsset).filter(MediaAsset.owner_id == user.id, MediaAsset.kind == "audio", MediaAsset.deleted_at.is_(None), MediaAsset.created_at < cutoff.replace(tzinfo=None)).all()
    removed = 0
    for m in rows:
        m.deleted_at = _now()
        p = Path(settings.upload_dir) / m.storage_key
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass
        removed += 1
    # Voice artifacts follow the same retention setting as ordinary audio.
    for a in db.query(SpeechAsset).filter(SpeechAsset.owner_id == user.id, SpeechAsset.deleted_at.is_(None)).all():
        if a.created_at.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
            if a.storage_key:
                try: (settings.tts_cache_dir / a.storage_key).unlink(missing_ok=True)
                except OSError: pass
            a.deleted_at = _now(); removed += 1
    for c in db.query(SpeechTtsCache).filter(SpeechTtsCache.owner_id == user.id).all():
        if c.last_used_at.replace(tzinfo=None) < cutoff.replace(tzinfo=None):
            try: (settings.tts_cache_dir / c.storage_key).unlink(missing_ok=True)
            except OSError: pass
            db.delete(c)
    sample_cutoff = _now() - timedelta(days=settings.voice_sample_ttl_days)
    for v in db.query(VoiceProfileVersion).join(VoiceProfile, VoiceProfile.id == VoiceProfileVersion.profile_id).filter(VoiceProfile.owner_id == user.id).all():
        if v.sample_key and v.created_at.replace(tzinfo=None) < sample_cutoff.replace(tzinfo=None):
            try: (settings.voice_sample_dir / v.sample_key).unlink(missing_ok=True)
            except OSError: pass
    if removed:
        db.add(DeletionRecord(owner_id=user.id, scope="audio", status="completed", detail={"removed": removed, "retention_days": days}))
    db.commit()
    return {"removed": removed, "retention_days": days}


@router.get("/account/export")
def export_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    meetings = db.query(Meeting).filter(Meeting.owner_id == user.id).all()
    data = {
        "exported_at": _now().isoformat(), "format": "superaspen.account.v1",
        "user": {"id": user.id, "email": user.email, "name": user.name, "headline": user.headline, "created_at": user.created_at.isoformat()},
        "consent": consent_out(_consent(user.id, db)),
        "rules": get_rules(user, db),
        "copies": [{"id": c.id, "title": c.title, "version": c.version, "content": c.content, "updated_at": c.updated_at.isoformat()} for c in db.query(PersonalCopy).filter(PersonalCopy.owner_id == user.id).all()],
        "meetings": [_export_payload(m, db, user) for m in meetings],
        "exercises": [attempt_out(a) for a in db.query(ExerciseAttempt).filter(ExerciseAttempt.owner_id == user.id).all()],
        "growth_evidence": [evidence_out(e) for e in db.query(GrowthEvidence).filter(GrowthEvidence.owner_id == user.id).all()],
        "usage": get_usage(user, db)["items"],
        "deletion_history": [{"scope": d.scope, "target_id": d.target_id, "at": d.created_at.isoformat()} for d in db.query(DeletionRecord).filter(DeletionRecord.owner_id == user.id).all()],
    }
    return JSONResponse(data, headers={"Content-Disposition": "attachment; filename=superaspen-account-export.json"})


@router.delete("/account")
def delete_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user.id
    counts: dict[str, int] = {}
    meetings = db.query(Meeting).filter(Meeting.owner_id == uid).all()
    for m in meetings:
        _purge_voice_meetings(db, [m.id])
        a_ids = [a.id for a in db.query(Analysis).filter(Analysis.meeting_id == m.id).all()]
        if a_ids:
            db.query(GrowthEvidence).filter(GrowthEvidence.source_type == "meeting_review", GrowthEvidence.source_id.in_(a_ids)).delete(synchronize_session=False)
        for model in (Event, Turn, Question, Analysis, Participant):
            db.query(model).filter(model.meeting_id == m.id).delete(synchronize_session=False)
        db.delete(m)
    counts["meetings"] = len(meetings)
    copies = db.query(PersonalCopy).filter(PersonalCopy.owner_id == uid).all()
    for c in copies:
        db.query(CopyVersion).filter(CopyVersion.copy_id == c.id).delete(synchronize_session=False)
        db.delete(c)
    counts["copies"] = len(copies)
    owned_tpl = db.query(Template).filter(Template.owner_id == uid).all()
    for t in owned_tpl:
        db.query(TemplateRevision).filter(TemplateRevision.template_id == t.id).delete(synchronize_session=False)
        db.delete(t)
    counts["templates"] = len(owned_tpl)
    counts["exercises"] = db.query(ExerciseAttempt).filter(ExerciseAttempt.owner_id == uid).delete(synchronize_session=False)
    db.query(GrowthEvidence).filter(GrowthEvidence.owner_id == uid).delete(synchronize_session=False)
    db.query(UsageRecord).filter(UsageRecord.owner_id == uid).delete(synchronize_session=False)
    media = db.query(MediaAsset).filter(MediaAsset.owner_id == uid).all()
    for m in media:
        try:
            p = Path(settings.upload_dir) / m.storage_key
            if p.exists():
                p.unlink()
        except OSError:
            pass
        db.delete(m)
    counts["media"] = len(media)
    # Voice profiles, samples, TTS assets, caches, captures and bindings.
    profiles = db.query(VoiceProfile).filter(VoiceProfile.owner_id == uid).all()
    for prof in profiles:
        for v in db.query(VoiceProfileVersion).filter(VoiceProfileVersion.profile_id == prof.id).all():
            if v.provider_voice_id:
                try:
                    asyncio.run(speech.delete_provider_voice(v.provider, v.provider_voice_id))
                except Exception:
                    pass
            for key in (v.sample_key, v.preview_key):
                if key:
                    try: (settings.voice_sample_dir / key).unlink(missing_ok=True)
                    except OSError: pass
            db.delete(v)
        db.flush()
    for a in db.query(SpeechAsset).filter(SpeechAsset.owner_id == uid).all():
        if a.storage_key:
            try: (settings.tts_cache_dir / a.storage_key).unlink(missing_ok=True)
            except OSError: pass
        db.delete(a)
    for c in db.query(SpeechTtsCache).filter(SpeechTtsCache.owner_id == uid).all():
        try: (settings.tts_cache_dir / c.storage_key).unlink(missing_ok=True)
        except OSError: pass
        db.delete(c)
    db.query(SpeechCapture).filter(SpeechCapture.user_id == uid).delete(synchronize_session=False)
    db.query(MicSegment).filter(MicSegment.user_id == uid).delete(synchronize_session=False)
    db.query(VoiceBinding).filter(VoiceBinding.owner_id == uid).delete(synchronize_session=False)
    db.query(VoiceCleanupJob).filter(VoiceCleanupJob.owner_id == uid).delete(synchronize_session=False)
    for prof in profiles:
        db.delete(prof)
    db.query(MeetingMember).filter(MeetingMember.user_id == uid).delete(synchronize_session=False)
    counts["voice_profiles"] = len(profiles)
    db.query(SettingRule).filter(SettingRule.key == f"rules:{uid}").delete(synchronize_session=False)
    db.query(Consent).filter(Consent.user_id == uid).delete(synchronize_session=False)
    counts["deletion_records"] = db.query(DeletionRecord).filter(DeletionRecord.owner_id == uid).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return {"deleted": True, "counts": counts}
