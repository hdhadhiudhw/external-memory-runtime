""" psyche 的状态、演化与行为约束。

四个纯函数，没有 I/O，没有全局状态：

    step(state, events, now, params)   -> Psyche     纯：同样输入同样输出
    triggers(state, params)            -> list[Trigger]
    render(state, profile, memory, budget) -> str    固定四段，前两段稳定
    unmapped()                         -> list[str]  没有位置的东西

关于"数值就是人格"：本模块只提供默认值与区间。人格（persona）负责把量落到区间里的
某一点；代码里出现的任何阈值都必须能被 persona 覆盖，否则空白体就带着作者的性格出生。
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field

DAY = 86400.0

# ── 默认参数（全部可被 persona 覆盖）─────────────────────────────────
# 这些数字是"一个中性默认值"，不是任何具体人格的调校结果。
DEFAULT_PARAMS: dict = {
    # 心情
    "mood_baseline": 50.0,      # 静息点：没有事件时会回到这里
    "mood_praise": 6.0,         # 被夸一次
    "mood_correction": -10.0,   # 被指出说错了
    "mood_ignored": -4.0,       # 说了话没人接
    "mood_recover_per_hour": 1.5,   # 每小时向基线回归的量

    # 精力
    "energy_baseline": 60.0,
    "energy_cost_message": -0.8,
    "energy_recover_per_hour": 2.5,

    # 冲动（0-1）：drives 的"自然衰减"用半衰期描述，避免硬编码每步减多少
    "drive_decay_half_life_s": 6 * 3600.0,
    "talk_on_message": 0.35,    # 有人找她 → 想说话
    "talk_on_own_urge": 0.10,
    "share_on_praise": 0.15,
    "alone_on_correction": 0.20,
    "alone_on_ignored": 0.15,

    # 关系量（0-100 累计，不衰减；人格决定"多难被影响"）
    "trust_on_praise": 5.0,
    "trust_on_correction": -2.0,
    "kept_on_kept": 4.0,
    "corrected_on_correction": 1.0,
    "ignored_on_ignored": 1.0,

    # 行为触发点（人格可覆盖；改了会影响行为，不只是显示）
    "short_reply_below_mood": 30.0,      # 心情低于此值：句子变短
    "no_proactive_below_energy": 25.0,   # 精力低于此值：不再主动
    "eager_talk_above": 0.80,            # 冲动高于此值：不等时段也想开口
    "avoid_topic_above_corrected": 3.0,  # 同一话题被纠正这么多次：永久回避
    "care_above_trust": 60.0,            # 信任高于此值：才允许"关心"类表达
}

CLAMP = {
    "mood": (0.0, 100.0),
    "energy": (0.0, 100.0),
}

DRIVE_NAMES = ("talk", "share", "alone")
RELATION_NAMES = ("trust", "kept", "corrected", "ignored")


@dataclass(frozen=True)
class Event:
    """一次外部事件。kind 是有限集合，多余字段放 payload。

    刻意不做"任意字符串 kind"：事件类型是机制的一部分，人格不该新增类型，
    否则 step() 就无法被回放验证。
    """
    kind: str          # message / praise / correction / ignored / kept / silence / tick
    at: int            # 秒级时间戳
    weight: float = 1.0
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Trigger:
    """一条行为约束。不是"建议"，是"这一轮必须这么做"。"""
    kind: str          # short_reply / no_proactive / eager / avoid_topic / care /
                       #         soften / ask_question
    reason: str
    strength: float = 1.0


@dataclass
class Psyche:
    mood: float = 50.0
    baseline: float = 50.0
    energy: float = 60.0
    drives: dict = field(default_factory=lambda: {k: 0.0 for k in DRIVE_NAMES})
    relation: dict = field(default_factory=lambda: {k: 0.0 for k in RELATION_NAMES})
    cause_log: list = field(default_factory=list)
    last_ts: int = 0

    # ---------- 序列化 ----------
    def to_dict(self) -> dict:
        return {
            "mood": round(self.mood, 4),
            "baseline": round(self.baseline, 4),
            "energy": round(self.energy, 4),
            "drives": {k: round(float(self.drives.get(k, 0.0)), 4) for k in DRIVE_NAMES},
            "relation": {k: round(float(self.relation.get(k, 0.0)), 4) for k in RELATION_NAMES},
            "cause_log": copy.deepcopy(self.cause_log),
            "last_ts": self.last_ts,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Psyche":
        d = data or {}
        p = cls()
        p.mood = float(d.get("mood", p.mood))
        p.baseline = float(d.get("baseline", p.baseline))
        p.energy = float(d.get("energy", p.energy))
        for k, v in (d.get("drives") or {}).items():
            if k in DRIVE_NAMES:
                p.drives[k] = float(v)
        for k, v in (d.get("relation") or {}).items():
            if k in RELATION_NAMES:
                p.relation[k] = float(v)
        p.cause_log = list(d.get("cause_log") or [])
        p.last_ts = int(d.get("last_ts", 0))
        return p


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else hi if v > hi else v


def _apply_params(params: dict | None) -> dict:
    p = dict(DEFAULT_PARAMS)
    if params:
        for k, v in params.items():
            if k in p:
                p[k] = v
    return p


def step(state: Psyche, events: list[Event], now: int,
         params: dict | None = None) -> Psyche:
    """给定状态 + 事件 + 时间，算出新状态。纯函数，不改入参。

    演化顺序（固定，不因人格而变）：
        1) 时间流逝：mood/energy 向基线回归，drives 按半衰期衰减
        2) 事件效果：按固定表施加
        3) 截断：mood/energy 0-100，drives 0-1
        4) 记因：每条变化写进 cause_log（可归因）
    """
    p = _apply_params(params)
    s = copy.deepcopy(state)

    # 1) 时间流逝（用 now 与 state.last_ts 的差，不用真实时钟）
    dt_h = max(0.0, (now - s.last_ts) / 3600.0) if s.last_ts else 0.0
    if dt_h:
        # 向基线回归：指数逼近，但保留可解释的上下限
        pull = min(1.0, p["mood_recover_per_hour"] * dt_h / max(1.0, abs(s.baseline - s.mood) or 1.0))
        s.mood += (s.baseline - s.mood) * pull
        s.energy += (p["energy_baseline"] - s.energy) * min(
            1.0, p["energy_recover_per_hour"] * dt_h / max(1.0, abs(p["energy_baseline"] - s.energy) or 1.0))
        half = p["drive_decay_half_life_s"]
        if half > 0:
            keep = 0.5 ** (dt_h * 3600.0 / half)
            for k in DRIVE_NAMES:
                s.drives[k] = float(s.drives.get(k, 0.0)) * keep

    # 2) 事件效果
    for e in events:
        w = float(e.weight)
        if e.kind == "praise":
            s.mood += p["mood_praise"] * w
            s.drives["share"] = min(1.0, s.drives["share"] + p["share_on_praise"] * w)
            s.relation["trust"] += p["trust_on_praise"] * w
            s.cause_log.append({"at": e.at, "kind": e.kind, "d_mood": round(p["mood_praise"] * w, 3)})
        elif e.kind == "correction":
            s.mood += p["mood_correction"] * w
            s.drives["alone"] = min(1.0, s.drives["alone"] + p["alone_on_correction"] * w)
            s.relation["trust"] += p["trust_on_correction"] * w
            s.relation["corrected"] += p["corrected_on_correction"] * w
            s.cause_log.append({"at": e.at, "kind": e.kind, "d_mood": round(p["mood_correction"] * w, 3)})
        elif e.kind == "ignored":
            s.mood += p["mood_ignored"] * w
            s.drives["alone"] = min(1.0, s.drives["alone"] + p["alone_on_ignored"] * w)
            s.relation["ignored"] += p["ignored_on_ignored"] * w
            s.cause_log.append({"at": e.at, "kind": e.kind, "d_mood": round(p["mood_ignored"] * w, 3)})
        elif e.kind == "kept":
            s.relation["kept"] += p["kept_on_kept"] * w
            s.cause_log.append({"at": e.at, "kind": e.kind, "d_kept": round(p["kept_on_kept"] * w, 3)})
        elif e.kind == "message":
            s.energy += p["energy_cost_message"] * w
            s.drives["talk"] = min(1.0, s.drives["talk"] + p["talk_on_message"] * w)
            s.cause_log.append({"at": e.at, "kind": e.kind, "d_energy": round(p["energy_cost_message"] * w, 3)})
        elif e.kind == "own_urge":
            s.drives["talk"] = min(1.0, s.drives["talk"] + p["talk_on_own_urge"] * w)
        # silence / tick 只有时间效果，没有额外事件效果

    # 3) 截断
    s.mood = _clamp(s.mood, *CLAMP["mood"])
    s.energy = _clamp(s.energy, *CLAMP["energy"])
    for k in DRIVE_NAMES:
        s.drives[k] = _clamp(float(s.drives.get(k, 0.0)), 0.0, 1.0)

    s.last_ts = int(now)
    # cause_log 只留最近 100 条：它是解释用的，不是账本
    s.cause_log = s.cause_log[-100:]
    return s


def triggers(state: Psyche, params: dict | None = None) -> list[Trigger]:
    """这个状态下行为该受什么约束。每条都必须对应一个真实的输出变化。"""
    p = _apply_params(params)
    out: list[Trigger] = []
    if state.mood < p["short_reply_below_mood"]:
        out.append(Trigger("short_reply", "心情低：句子变短、不展开", 1.0 - state.mood / 100.0))
    if state.energy < p["no_proactive_below_energy"]:
        out.append(Trigger("no_proactive", "精力低：这一轮不主动开口", 1.0))
    if state.drives.get("talk", 0.0) > p["eager_talk_above"]:
        out.append(Trigger("eager", "想说话的冲动很高：不必等到时段也想开口",
                           state.drives["talk"]))
    if state.relation.get("corrected", 0.0) > p["avoid_topic_above_corrected"]:
        out.append(Trigger("avoid_topic", "同一话题被纠正太多次：永久回避该话题", 1.0))
    if state.relation.get("trust", 0.0) > p["care_above_trust"]:
        out.append(Trigger("care", "信任够高：允许关心类表达", state.relation["trust"] / 100.0))
    return out


def render(state: Psyche, profile: dict, memory, budget: dict | None = None) -> str:
    """把状态渲染成提示词。固定四段，顺序不能变（前两段稳定才有缓存命中）。

        [人设] 你是 {name}。{persona}
        [状态] 心情 / 冲动 / 今日主动次数
        [关系] 认识天数 / 被纠正次数 / 边界
        [记忆] profile + summaries + recalled
    """
    budget = budget or {}
    prof = profile or {}
    name = prof.get("name") or "它"
    persona = prof.get("persona") or ""
    lines: list[str] = []

    # 第 1 段：来自用户（人格）
    lines.append("[人设] 你是 %s。%s" % (name, persona))

    # 第 2 段：系统生成的状态（数值只来自代码，不来自模型）
    lines.append(
        "[状态] 你现在心情 %.0f（基线 %.0f），精力 %.0f；想说话的冲动 %.2f。"
        "今天已主动开口 %d 次，上限 %d 次。"
        % (state.mood, state.baseline, state.energy, state.drives.get("talk", 0.0),
           int(budget.get("proactive_today", 0)), int(budget.get("proactive_limit", 0))))

    # 第 3 段：关系量
    days = int(budget.get("known_days", 0))
    boundaries = budget.get("boundaries") or ""
    lines.append(
        "[关系] 你们认识了 %d 天；被纠正过 %.0f 次；边界：%s"
        % (days, state.relation.get("corrected", 0.0), boundaries or "（未设）"))

    # 第 4 段：记忆（稳定前缀优先：档案 → 摘要 → 召回）
    mem_parts: list[str] = []
    if memory is not None:
        if getattr(memory, "profile", None):
            mem_parts.append(json.dumps(memory.profile, ensure_ascii=False))
        summaries = getattr(memory, "summaries", None) or []
        texts = []
        for s in summaries[-20:]:
            texts.append(s.get("text", "") if isinstance(s, dict) else str(s))
        if texts:
            mem_parts.append("；".join(t for t in texts if t))
    recalled = budget.get("recalled") or []
    if recalled:
        mem_parts.append("可能相关：" + " / ".join(str(x) for x in recalled))
    lines.append("[记忆] " + ("\n".join(mem_parts) if mem_parts else "（还没有）"))
    return "\n".join(lines)


def unmapped() -> list[str]:
    """旧实现里有、但 psyche 契约里还没有位置的东西。

    要求：不许悄悄丢。要么在这里挂着，要么在别处有归属。
    """
    return [
        "课程表（哪些时段有什么内容）—— 属于具体人格的日常，不在机制层",
        "日记 / 说说 / 信件等表达渠道 —— 属于渠道与人格，不在状态里",
        "游戏陪伴模式 —— 渠道特化，不在机制层",
        "称呼表与别名 —— 属于关系史，由用户提供",
        "雷区清单 —— 属于人格边界，由用户提供（render 只保留占位）",
        "共同经历条目 —— 属于记忆层，不在 psyche",
        "好感度在群聊与私聊的分别统计 —— 目前 relation 是单值，未按场景拆分",
        "欲望的十几种具体文案 —— 机制只需要 kind 与强度，文案由人格层提供",
    ]
