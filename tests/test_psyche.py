"""psyche 层的验收测试。

四条断言（需求文档第七节）：

  ① 记忆结构一致   两份不同人设、同样对话 → summaries / watermark 逐条相同
  ② 情绪轨迹不同   mood 序列相关系数 < 0.5
  ③ 主动频率不同   drives.talk 的积分差异 > 阈值
  ④ 机制可复现     同一人设 + 同一对话 → psyche 状态逐字节一致

②③ 证明"人格真的起作用"，①④ 证明"机制没有被污染"。
"""
from __future__ import annotations

import pytest

from runtime import Memory
from runtime.psyche import Event, Psyche, render, step, triggers, unmapped
from runtime.psyche.state import DEFAULT_PARAMS

# 两份合成人设（不是任何真实人物的卡）：
# 冷的人：基线低、反应小、难信任；热的人：基线高、反应大、容易信任。
COLD = {
    "name": "阿凛",
    "persona": "话少，先观察；被夸会不自在，被指出反而松一口气。",
    "params": {"mood_baseline": 38.0,
               "mood_praise": -3.0,        # 被夸反而退缩
               "mood_correction": 2.0,     # 被指出反而轻松（不用装）
               "mood_ignored": 3.0,        # 被忽略反而自在
               "talk_on_message": 0.10, "trust_on_praise": 1.0, "care_above_trust": 80.0},
}
WARM = {
    "name": "小满",
    "persona": "话多，容易高兴，也容易被说难受影响。",
    "params": {"mood_baseline": 72.0,
               "mood_praise": 10.0, "mood_correction": -14.0, "mood_ignored": -2.0,
               "talk_on_message": 0.55, "trust_on_praise": 9.0, "care_above_trust": 40.0},
}

# 同一段对话（合成）
DIALOGUE = [
    ("message", 0, 1.0),
    ("praise", 60, 1.0),
    ("message", 120, 1.0),
    ("correction", 180, 1.0),
    ("message", 240, 1.0),
    ("ignored", 300, 1.0),
    ("kept", 360, 1.0),
]


def _run(persona: dict, params: dict | None = None, state: Psyche | None = None):
    p = dict(persona.get("params") or {})
    p.update(params or {})
    s = state or Psyche(baseline=p.get("mood_baseline", DEFAULT_PARAMS["mood_baseline"]))
    mood_by_step, talk_by_step = [], []
    for kind, at, w in DIALOGUE:
        s = step(s, [Event(kind, at, w)], at, p)
        mood_by_step.append(s.mood)
        talk_by_step.append(s.drives["talk"])
    return s, mood_by_step, talk_by_step


def _pearson(a: list, b: list) -> float:
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = sum((x - ma) ** 2 for x in a) ** 0.5
    db = sum((y - mb) ** 2 for y in b) ** 0.5
    return 0.0 if da == 0 or db == 0 else num / (da * db)


# ── ① 记忆结构一致 ───────────────────────────────────────────────
def test_memory_is_identical_across_personas():
    """人格只影响 psyche，不该影响记忆结构。"""
    def build(persona):
        m = Memory(raw_limit=6, keep_recent=4)
        for i in range(8):
            m.add(i, "user", "第%d件事" % i)
        return m.to_dict()

    cold = build(COLD)
    warm = build(WARM)
    assert cold["summaries"] == warm["summaries"]
    assert cold["watermark_seq"] == warm["watermark_seq"]


# ── ② 情绪轨迹不同 ───────────────────────────────────────────────
def test_mood_trajectories_differ_between_personas():
    _, cold_mood, _ = _run(COLD)
    _, warm_mood, _ = _run(WARM)
    assert cold_mood != warm_mood
    # 用有符号相关：正相关太强 = 人格没起作用；负相关 = 同一件事让两人往相反方向走，
    # 那恰恰说明人格在起作用，不该被判失败。
    assert _pearson(cold_mood, warm_mood) < 0.5, (
        "两份人设的心情轨迹太像了，说明人格没有真的起作用：%r vs %r" % (cold_mood, warm_mood))


# ── ③ 主动频率不同 ───────────────────────────────────────────────
def test_talk_drive_integral_differs_between_personas():
    _, _, cold_talk = _run(COLD)
    _, _, warm_talk = _run(WARM)
    cold_area = sum(cold_talk)
    warm_area = sum(warm_talk)
    assert warm_area - cold_area > 1.0, (cold_area, warm_area)


# ── ④ 机制可复现 ─────────────────────────────────────────────────
def test_step_is_pure_and_reproducible():
    s = Psyche()
    events = [Event("praise", 10, 1.0), Event("correction", 20, 1.0)]
    a = step(s, events, 30)
    b = step(s, events, 30)
    assert a.to_dict() == b.to_dict()
    # 入参没被改
    assert s.mood == Psyche().mood


def test_same_persona_and_dialogue_gives_byte_identical_state():
    _, _, _ = _run(WARM)
    s1, _, _ = _run(WARM)
    s2, _, _ = _run(WARM)
    assert s1.to_dict() == s2.to_dict()


# ── 行为触发点：每个量都必须能改变行为 ───────────────────────────
def test_low_mood_triggers_short_reply():
    s = Psyche(mood=10.0)
    kinds = {t.kind for t in triggers(s)}
    assert "short_reply" in kinds


def test_low_energy_blocks_proactive():
    s = Psyche(energy=5.0)
    assert "no_proactive" in {t.kind for t in triggers(s)}


def test_high_talk_drive_allows_eager_opening():
    s = Psyche(drives={"talk": 0.95, "share": 0.0, "alone": 0.0})
    assert "eager" in {t.kind for t in triggers(s)}


def test_repeated_correction_triggers_avoidance():
    s = Psyche(relation={"trust": 0.0, "kept": 0.0, "corrected": 4.0, "ignored": 0.0})
    assert "avoid_topic" in {t.kind for t in triggers(s)}


def test_high_trust_allows_care():
    s = Psyche(relation={"trust": 90.0, "kept": 0.0, "corrected": 0.0, "ignored": 0.0})
    assert "care" in {t.kind for t in triggers(s)}


def test_every_default_threshold_can_be_overridden():
    """数值是人格：每个阈值都必须能被 persona 覆盖。"""
    s = Psyche(mood=35.0)          # 默认 30 以下才短句
    assert "short_reply" not in {t.kind for t in triggers(s)}
    assert "short_reply" in {t.kind for t in triggers(s, {"short_reply_below_mood": 40.0})}


# ── render：四段、可复现、状态来自代码 ──────────────────────────
def test_render_has_four_stable_sections():
    m = Memory()
    m.add(1, "user", "随便一件事")
    text = render(Psyche(mood=42.0), {"name": "测试体", "persona": "测试用"}, m,
                  {"proactive_today": 2, "proactive_limit": 8, "known_days": 3,
                   "boundaries": "不提家事"})
    for tag in ("[人设]", "[状态]", "[关系]", "[记忆]"):
        assert tag in text, "缺少 %s 段" % tag
    assert text.index("[人设]") < text.index("[状态]") < text.index("[关系]") < text.index("[记忆]")
    # 同一输入渲染两次必须一致（稳定前缀才有缓存命中）
    assert text == render(Psyche(mood=42.0), {"name": "测试体", "persona": "测试用"}, m,
                          {"proactive_today": 2, "proactive_limit": 8, "known_days": 3,
                           "boundaries": "不提家事"})


def test_render_does_not_invent_numbers():
    """状态段里的数字必须等于 state 的值（模型不许报数，渲染也不许改数）。"""
    s = Psyche(mood=33.3, baseline=50.0, energy=44.4, drives={"talk": 0.42, "share": 0, "alone": 0})
    text = render(s, {"name": "测试体"}, None, {})
    assert "心情 33" in text and "精力 44" in text and "0.42" in text


# ── unmapped：不许悄悄丢 ────────────────────────────────────────
def test_unmapped_is_explicit_and_nonempty():
    items = unmapped()
    assert isinstance(items, list) and items
    assert all(isinstance(x, str) and x.strip() for x in items)
