"""AI provider gateway.

Provider is `local` by default: a deterministic, rule-driven facilitator used for demo/test
without API keys. When configured with DashScope credentials the same interface can be
backed by a remote LLM/TTS provider; callers must record UsageRecord for every call.
"""
from __future__ import annotations

import json
import os
import urllib.request
from typing import Any


class LocalFacilitator:
    name = "local"
    model = "superaspen-facilitator-v1"

    def reply(self, *, config: dict, actor: str, player_text: str, history: list[dict], progress: int, turn_no: int) -> str:
        roles = {r["id"]: r for r in config.get("roles", [])}
        role = roles.get(actor, {"name": actor, "title": "参会者", "stance": "", "style": "直接、务实"})
        player = next((r for r in config.get("roles", []) if r.get("seat") == "player"), {"name": "参会者"})
        agenda = config.get("agenda") or [{"title": "核心议题"}]
        topic = agenda[progress % len(agenda)].get("title", "核心议题")
        goal = config.get("goal", "推动会议达成清晰结论")
        stage = int(config.get("stage", 1) or 1)
        snippet = _clip(player_text.replace("\n", " ").strip(" ，。！？,.!?"), 30)
        if not snippet:
            snippet = "当前进展"
        prior = [h["content"] for h in history if h.get("actor") not in (actor, player.get("id")) and h.get("content")]
        other = _clip(prior[-1], 24) if prior else ""
        if role.get("seat") == "host":
            if progress == 0 and turn_no == 0:
                v = config.get("variants", [{}])[0]
                label = next((x.get("label", "") for x in config.get("variants", []) if x.get("key") == v.get("key")), "")
                return f"各位好，欢迎来到本次会议。今天我们的目标很明确：{goal}。当前情境是「{label or topic}」。先请{player.get('name', '你')}用一分钟说说你的初步判断和依据，其他人稍后补充。"
            evidence_bank = [
                f"你提到「{snippet}」。我想先确认一下：这个判断背后最关键的证据是什么？能否举一个具体的事实或数字？",
                f"关于「{snippet}」，如果我们现在就要做取舍，你认为最应该优先保证的是什么？为什么？",
                f"从「{topic}」推进到下一步，你刚才的思路还缺少什么条件？谁来负责、什么时候能看到结果？",
                f"我注意到{('刚才' + other + '提到一个不同角度，') if other else ''}你的方案和它之间如何兼顾？如果只能保留一个，你会怎么选？",
            ]
            word = evidence_bank[(max(progress, 1) + turn_no) % len(evidence_bank)]
            if stage >= 2 and progress % 2 == 0:
                word += " 请尽量给出可验证的事实，而不是只表达立场。"
            return word
        # AI peer — give persona a consistent stance then challenge / add.
        stance = role.get("stance") or role.get("knowledge", [""])[0] if role.get("knowledge") else role.get("stance") or ""
        stance = _clip(stance, 40)
        openers = ["我部分认同这个方向，但有一个现实约束需要摆到桌面上。", "我保留意见。换个角度看，这件事可能没有这么简单。", "我可以补充一个大家还没充分讨论的点。"]
        opener = openers[(turn_no + len(actor)) % len(openers)]
        point = f"从{role.get('title') or '我的'}视角看，{stance or '落地条件和责任边界要先说清楚'}。"
        bridge = f"你刚才说「{snippet}」，"
        tail = [
            "如果这一点不能在会上一并定下来，后面的计划很容易停在纸面上。",
            "我不是反对目标，而是希望别把假设当成已经验证的事实。",
            "我们能不能把这个问题拆开，一项一项确认由谁拍板？",
        ][(turn_no + progress) % 3]
        return f"{opener}{bridge}{point}{tail}"

    def review(self, *, config: dict, turns: list[dict]) -> dict:
        return heuristics_review(config, turns)

    def summarize(self, *, config: dict, turns: list[dict]) -> dict:
        return heuristics_summary(config, turns)


def _clip(text: Any, n: int) -> str:
    s = str(text or "").strip()
    return s if len(s) <= n else s[:n].rstrip() + "…"


def heuristics_review(config: dict, turns: list[dict]) -> dict:
    player_turns = [t for t in turns if t.get("is_player") and len(str(t.get("text", "")).strip()) >= 2]
    texts = [str(t["text"]).strip() for t in player_turns]
    all_text = " ".join(texts)
    n = len(texts)
    avg_len = (sum(len(t) for t in texts) / n) if n else 0
    connectors = ("首先", "其次", "因此", "所以", "但是", "然而", "同时", "最终", "一方面", "另一方面", "总之", "不过")
    conn_count = sum(all_text.count(w) for w in connectors)
    evidence_words = ("数据", "报告", "事实", "因为", "根据", "例如", "比如", "案例", "证据", "调研", "%", "％")
    ev_count = sum(all_text.count(w) for w in evidence_words) + sum(1 for ch in all_text if ch.isdigit())
    listening_words = ("你刚才", "你提到", "正如", "我理解", "回应", "同意你的", "补充一点", "你说得")
    listen_count = sum(all_text.count(w) for w in listening_words)
    question_count = all_text.count("？") + all_text.count("?") + sum(all_text.count(w) for w in ("吗", "是否", "如何", "为什么", "怎么"))
    action_words = ("负责", "下一步", "时间", "截止", "节点", "行动", "计划", "确认", "决定", "结论")
    action_count = sum(all_text.count(w) for w in action_words)
    empathy_words = ("理解", "感受", "担心", "顾虑", "辛苦", "换位", "认可")
    empathy_count = sum(all_text.count(w) for w in empathy_words)
    filler = sum(all_text.count(w) for w in ("然后", "就是", "那个", "那个那个", "呃", "嗯"))
    heat_words = ("我不知道", "随便", "都行", "无所谓", "反正", "你说呢")
    heat = sum(all_text.count(w) for w in heat_words)

    def clamp(v: float) -> int:
        return int(max(38, min(96, round(v))))

    clarity = clamp(52 + min(avg_len, 70) * 0.35 + min(n, 5) * 2 - filler * 2 - len(texts and [t for t in texts if len(t) < 8]) * 3)
    structure = clamp(48 + min(conn_count, 6) * 6 + min(avg_len, 60) * 0.18)
    listening = clamp(48 + min(listen_count, 4) * 9 + min(empathy_count, 3) * 4)
    questioning = clamp(46 + min(question_count, 5) * 7 + (4 if "元" not in all_text and question_count else 0))
    influence = clamp(48 + min(ev_count, 6) * 6 + min(conn_count, 4) * 3)
    adaptability = clamp(54 + min(n, 6) * 5 - heat * 4 + (6 if question_count else 0))
    pacing = clamp(62 + (8 if 0 < avg_len <= 150 else 0) - (8 if avg_len > 220 else 0) + min(n, 4) * 2)
    consensus = clamp(46 + min(action_count, 6) * 7 + (5 if "同意" in all_text or "共识" in all_text else 0))
    dims = [
        ("clarity", "表达清晰", clarity, "观点是否一句话就能被听懂、有没有口头禅稀释重点。", "每次发言先给结论句，再用两层理由支撑；把“然后/就是”换成停顿。"),
        ("structure", "逻辑结构", structure, "是否用总分总或因果链组织观点。", "尝试「结论—理由—例子—回扣」四步法，每段只放一个核心意思。"),
        ("listening", "倾听共情", listening, "是否先回应对方再表达自己。", "先复述对方一句关键话并确认感受，再给出你的判断。"),
        ("questioning", "提问洞察", questioning, "是否通过问题澄清立场与风险。", "会前准备三个开放式问题，追问具体事实、影响和下一步。"),
        ("influence", "说服影响", influence, "是否用事实、依据和取舍打动人。", "一个观点配一条证据和一个具体场景，少用形容词。"),
        ("adaptability", "临场应变", adaptability, "面对追问是否稳住并能接住。", "被追问时先承认不确定的部分，再说明你会如何验证。"),
        ("pacing", "节奏掌控", pacing, "发言长度和展开是否恰当。", "核心发言控制在 40–90 秒，先试说再补充细节。"),
        ("consensus", "共识推进", consensus, "是否推动会议走向决定与行动。", "每轮讨论结束前主动总结分歧，并提出谁在何时做什么。"),
    ]
    dim_objs = []
    for key, label, score, criterion, adv in dims:
        ev = None
        for t in reversed(player_turns):
            if t.get("text", "").strip():
                ev = {"event_id": t.get("event_id"), "turn_id": t.get("id"), "quote": _clip(t["text"], 90)}
                break
        dim_objs.append({"key": key, "label": label, "score": score, "criterion": criterion,
                         "summary": criterion, "advice": adv, "evidence": [ev] if ev else []})
    overall = int(round(sum(d[2] for d in dims) / len(dims)))
    strengths = [d[1] for d in sorted(dims, key=lambda x: -x[2])[:2]]
    improvements = [d[1] for d in sorted(dims, key=lambda x: x[2])[:2]]
    highlights = []
    for t in player_turns:
        txt = t.get("text", "").strip()
        if len(txt) >= 18 and (any(w in txt for w in ("我认为", "我的观点", "首先", "建议", "因此"))):
            highlights.append({"event_id": t.get("event_id"), "turn_id": t.get("id"), "quote": _clip(txt, 110), "reason": "观点表达较完整"})
            break
    if not highlights and player_turns:
        t = player_turns[0]
        highlights.append({"event_id": t.get("event_id"), "turn_id": t.get("id"), "quote": _clip(t.get("text", ""), 110), "reason": "你的第一次主动表达"})
    focus = config.get("focus") or improvements
    invalid_note = "本地启发式复盘，依据你在会中的发言文本；非云端大模型评分。" if not player_turns else "本地启发式复盘，依据你在会中的发言文本；非云端大模型评分。"
    return {
        "overall_score": overall, "provider": "local", "invalid_note": invalid_note,
        "dimensions": dim_objs, "strengths": strengths, "improvements": improvements,
        "highlights": highlights, "focus": focus,
        "practice_plan": [
            {"title": f"专项练习：{improvements[0]}", "why": f"本场该项得分 {min(dims, key=lambda d: d[2])[2]}，是当前最值得投入的杠杆。", "action": "选择对应专项练习，完成 1 次并做 1 次重练。"},
            {"title": "重开会话：换一种说法", "why": "在相似情境中换一种表达，检验是否真的改变。", "action": "从时间轴选择关键时刻，重练或替换角色。"},
        ],
        "stats": {"player_turns": n, "avg_chars": round(avg_len, 1), "evidence_count": ev_count, "listening_count": listen_count},
    }


def heuristics_summary(config: dict, turns: list[dict]) -> dict:
    player_turns = [t for t in turns if t.get("is_player") and t.get("text", "").strip()]
    goal = config.get("goal", "")
    agenda = config.get("agenda") or []
    consensus: list[str] = []
    disagreements: list[str] = []
    unconfirmed: list[str] = []
    next_steps: list[str] = []
    for t in player_turns:
        txt = t["text"].strip()
        for sent in [s.strip() for s in txt.replace("；", "。").replace(";", "。").replace("！", "。").replace("!", "。").split("。") if s.strip()]:
            if any(w in sent for w in ("我们认为", "达成一致", "大家都同意", "共识是", "决定")):
                consensus.append(_clip(sent, 100))
            if any(w in sent for w in ("我决定", "我会", "下一步", "我来负责", "由我", "之前会", "截止")):
                next_steps.append(_clip(sent, 100))
            if any(w in sent for w in ("不同意", "但我觉得", "仍有分歧", "还有疑问", "存疑")):
                disagreements.append(_clip(sent, 100))
    if not consensus and player_turns:
        consensus.append("与会者围绕目标进行了初步讨论（待主持人确认）：" + _clip(player_turns[0]["text"], 80))
    if not next_steps:
        next_steps.append("尚未明确负责人和截止时间（待确认）")
    covered = " ".join(t.get("text", "") for t in turns if t.get("is_player"))
    for a in agenda:
        title = a.get("title", "")
        if title and title[:4] not in covered:
            unconfirmed.append(f"议程「{title}」尚未被充分回应")
    unconfirmed.append("以上为会议记录整理草稿，结论与行动项需与会者确认")
    if not disagreements:
        disagreements.append("暂未识别到明确的分歧点（不等于没有分歧）")
    label = next((v.get("label", "") for v in config.get("variants", []) if v.get("key") in (config.get("variant_key"), "A")), "")
    raw = f"会议目标：{goal}\n情境：{label}\n\n" + "\n".join(
        f"{t.get('actor_name', t.get('actor'))}：{t.get('text', '')}" for t in turns
    )
    return {"goal": goal, "consensus": consensus[:6], "disagreements": disagreements[:6], "unconfirmed": unconfirmed[:8], "next_steps": next_steps[:6], "raw_text": raw, "model": "local"}


class DashScopeLLM:
    """Best-effort OpenAI-compatible DashScope adapter. Never used unless explicitly configured."""
    name = "dashscope"

    def __init__(self, api_key: str, model: str = "qwen-plus"):
        self.api_key = api_key
        self.model = model

    def chat(self, messages: list[dict[str, str]], timeout: int = 30) -> str:
        req = urllib.request.Request(
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
            data=json.dumps({"model": self.model, "messages": messages, "temperature": 0.8}).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]


def get_provider() -> LocalFacilitator | DashScopeLLM:
    key = os.getenv("DASHSCOPE_API_KEY", "")
    if key and os.getenv("SUPERASPEN_PROVIDER", "local") == "dashscope":
        return DashScopeLLM(key, os.getenv("DASHSCOPE_LLM_MODEL", "qwen-plus"))
    return LocalFacilitator()
