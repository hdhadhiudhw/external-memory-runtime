"""回合执行：把渠道、记忆、调度、模型串成一个循环。

一次回合（turn）的完整顺序，顺序本身是有意义的：

    收到事件
      → 写入记忆（先记下，再决定要不要回应；否则"被跳过的消息"等于没发生）
      → 调度决定叫不叫（夜间门 / 去重）
          ├─ 不叫：同一条重复消息 → 丢弃；不同内容 → 进待办（deferred）
          └─ 叫：调模型
               ├─ 抛异常 → deliver(ok=False) → failed（不许假装成功）
               └─ 正常 → 写回复进记忆 → 渠道发送
                          ├─ 发送失败 → deliver(ok=False) → failed
                          └─ 发送成功 → deliver(ok=True) → replied，并标水位

两个状态码值得单独说：
  deferred —— "这一轮不处理"不等于"这条事件不存在"。压去重的旧事件要能在窗口过去后补处理，
              否则去重就从"去噪"变成了"丢消息"。
  failed   —— 模型报错或发送失败。它不计入 delivered，也不推进 last_wake_ts。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from .channel import Channel
from .memory import Memory
from .scheduler import Scheduler
from .state import atomic_write_json, load_json_or_prev


@dataclass
class TurnResult:
    status: str          # replied / skipped / deferred / failed
    reply: str = ""
    reason: str = ""

    def __bool__(self) -> bool:
        return self.status == "replied"


class Runtime:
    def __init__(self, channel: Channel, model,
                 memory: Memory | None = None,
                 scheduler: Scheduler | None = None,
                 state_path: str | None = None,
                 verbose: bool = False):
        self.channel = channel
        self.model = model
        self.mem = memory or Memory()
        self.sched = scheduler or Scheduler()
        self.state_path = state_path
        self.verbose = verbose

        self.pending: list[dict] = []       # 被去重挡下、需要补处理的事件
        self._last_text: str | None = None
        self._event_seq: int = 0            # 已处理事件计数（给渠道标水位用）

        if state_path and os.path.exists(state_path):
            self.load()

    def _say(self, line: str) -> None:
        if self.verbose:
            print(line)

    # ---------------- 一次回合 ----------------
    def turn(self, ts: int, key: str, text: str, reason: str = "event") -> TurnResult:
        is_dup = (text == self._last_text)      # 逐字重复 = 同一条消息
        self._last_text = text

        self._say("  [%s] 收到：%s" % (reason, text))

        should, why = self.sched.decide(key, ts, reason, has_new_message=True)
        if not should:
            self._say("  [跳过] %s" % why)
            self.sched.skipped.append((ts, key, why))
            # 去重挡住的是"这一轮不处理"，不是"这条事件不存在"：
            # 不同内容 → 进待办；同一条重复消息 → 丢弃。
            if not is_dup:
                self.pending.append({"ts": ts, "key": key, "text": text,
                                     "reason": reason})
                return TurnResult("deferred", reason=why)
            return TurnResult("skipped", reason=why)

        # 真正进入处理时才写记忆。
        # 被去重挡下的重复消息不写（它已经记过一次）；
        # 待办的会在 drain 时重新走这条路径，那时才写——写的是补处理的时间。
        self.mem.add(ts, "user", text)
        self._event_seq += 1

        try:
            reply = self.model.respond(self.mem, text, ts)
        except Exception as e:                  # noqa: BLE001 — 任何模型异常同等待遇
            self._say("  [失败] 模型报错：%s" % e)
            self._say("  [处理] 不假装成功：delivered=False")
            self.sched.deliver(key, ts, ok=False)
            return TurnResult("failed", reason="模型报错：%s" % e)

        self.mem.add(ts, "assistant", reply)

        if not self.channel.send(key, reply):
            self._say("  [失败] 渠道发送失败：delivered=False")
            self.sched.deliver(key, ts, ok=False)
            return TurnResult("failed", reply=reply, reason="发送失败")

        self.sched.deliver(key, ts, ok=True)
        self.channel.mark_read(key, self._event_seq)
        self._say("  [回复] %s" % reply)
        return TurnResult("replied", reply=reply)

    # ---------------- 补处理 ----------------
    def drain(self, ts: int) -> list[TurnResult]:
        """把被去重挡下的事件补处理掉（窗口过去后再跑）。

        没有这一步，"挡一次"就等于"丢一条"。
        """
        results = []
        while self.pending:
            item = self.pending.pop(0)
            # 用"窗口过去之后"的时间重放：否则重放时仍落在去重窗口内，会被反复挡住。
            ts = max(ts, item["ts"] + self.sched.dedupe_window_s + 1)
            results.append(self.turn(ts, item["key"], item["text"],
                                     reason="deferred"))
        return results

    # ---------------- 主动开口 ----------------
    def proactive(self, ts: int, key: str) -> TurnResult:
        """心跳/定时唤醒：由它自己决定说什么，而不是等人问。"""
        should, why = self.sched.decide(key, ts, "timeout", has_new_message=True)
        if not should:
            self.sched.skipped.append((ts, key, why))
            return TurnResult("skipped", reason=why)

        try:
            text = self.model.proactive(self.mem)
        except Exception as e:                  # noqa: BLE001
            self.sched.deliver(key, ts, ok=False)
            return TurnResult("failed", reason="模型报错：%s" % e)

        if not text:                            # 没什么可说：不叫，也不记账
            return TurnResult("skipped", reason="无话可说")

        self.mem.add(ts, "assistant", text)
        if not self.channel.send(key, text):
            self.sched.deliver(key, ts, ok=False)
            return TurnResult("failed", reply=text, reason="发送失败")

        self.sched.deliver(key, ts, ok=True)
        return TurnResult("replied", reply=text)

    # ---------------- 跑一批 ----------------
    def pump(self) -> list[TurnResult]:
        """把渠道里当前可读的事件全部处理完（不做长驻循环）。"""
        out = []
        for ev in self.channel.receive():
            out.append(self.turn(ev.ts, ev.key, ev.text, ev.reason))
        return out

    # ---------------- 持久化 ----------------
    def to_dict(self) -> dict:
        return {
            "memory": self.mem.to_dict(),
            "scheduler": self.sched.to_dict(),
            # 2026-12-01 修：_last_text 以前只活在内存里，
            # 重启后同一条重复消息会被当成"新内容"塞进 deferred。
            "last_text": self._last_text,
        }

    def save(self) -> None:
        if not self.state_path:
            return
        atomic_write_json(self.state_path, self.to_dict())

    def load(self) -> str:
        """返回实际读取的来源："main" 或 "prev"。"""
        data, src = load_json_or_prev(self.state_path)
        self.mem = Memory.from_dict(data.get("memory") or {})
        self.sched = Scheduler.from_dict(data.get("scheduler") or {})
        self._last_text = data.get("last_text")
        return src

    # ---------------- 观测 ----------------
    def stats(self) -> dict:
        return {"memory": self.mem.stats(), "scheduler": self.sched.stats(),
                "pending": len(self.pending)}
