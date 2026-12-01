"""唤醒调度：决定"要不要叫醒它"，以及"叫了但没送出去"怎么算。

三条规矩（每一条都对应一个真实踩过的坑）：
  ① 夜间（默认 22:00–08:00）没有新消息，不主动叫
  ② 同一键 60 秒内不叫第二次（去重）
  ③ 被挡住的唤醒必须返回 delivered=False —— 不能假装成功

第 ③ 条是这个模块最重要的语义：
    delivered=False 时**不许推进 last_wake_ts**，也**不许累加计数**。
    否则"没送到"会被记成"说过了"，对外报的活跃度就是假的。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Scheduler:
    dedupe_window_s: int = 60
    night_start: int = 22
    night_end: int = 8

    last_wake_ts: dict = field(default_factory=dict)   # key -> 上次成功唤醒时间
    attempts: dict = field(default_factory=dict)       # key -> 尝试次数（只算送达）
    delivered: dict = field(default_factory=dict)      # key -> 成功送达次数
    skipped: list = field(default_factory=list)        # (ts, key, reason)

    @staticmethod
    def _hour(ts: int) -> int:
        return (ts // 3600) % 24

    def is_night(self, ts: int) -> bool:
        h = self._hour(ts)
        return h >= self.night_start or h < self.night_end

    def night_gate(self, ts: int, has_new_message: bool) -> bool:
        """夜间且没有新消息 → 拦。返回 True 表示被拦。"""
        return self.is_night(ts) and not has_new_message

    def dedupe(self, key: str, ts: int) -> bool:
        """同一键在窗口内重复唤醒 → 拦。返回 True 表示被拦。"""
        last = self.last_wake_ts.get(key)
        return last is not None and (ts - last) < self.dedupe_window_s

    def decide(self, key: str, ts: int, reason: str,
               has_new_message: bool = True) -> tuple[bool, str]:
        """返回 (是否应该叫, 理由)。

        reason == "timeout" 时绕过去重：定时心跳本来就可能落在窗口内。
        """
        if self.night_gate(ts, has_new_message):
            return False, "夜间且无新消息"
        if reason != "timeout" and self.dedupe(key, ts):
            return False, "%d 秒内刚叫过" % self.dedupe_window_s
        return True, "ok"

    def deliver(self, key: str, ts: int, ok: bool = True) -> dict:
        """尝试投递。ok=False 表示"被挡住 / 发送失败"。

        只有真正送达才推进 last_wake_ts、才累加 attempts。
        """
        if not ok:
            self.skipped.append((ts, key, "投递失败"))
            return {"delivered": False, "reason": "投递失败"}
        self.last_wake_ts[key] = ts
        self.attempts[key] = self.attempts.get(key, 0) + 1
        self.delivered[key] = self.delivered.get(key, 0) + 1
        return {"delivered": True, "reason": "ok"}

    def stats(self) -> dict:
        return {
            "delivered": sum(self.delivered.values()),
            "skipped": len(self.skipped),
            "attempts": sum(self.attempts.values()),
        }

    # ---------- 持久化 ----------
    def to_dict(self) -> dict:
        return {
            "last_wake_ts": self.last_wake_ts,
            "attempts": self.attempts,
            "delivered": self.delivered,
            "dedupe_window_s": self.dedupe_window_s,
            "night_start": self.night_start,
            "night_end": self.night_end,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Scheduler":
        s = cls()
        s.last_wake_ts = data.get("last_wake_ts") or {}
        s.attempts = data.get("attempts") or {}
        s.delivered = data.get("delivered") or {}
        s.dedupe_window_s = data.get("dedupe_window_s", s.dedupe_window_s)
        s.night_start = data.get("night_start", s.night_start)
        s.night_end = data.get("night_end", s.night_end)
        return s
