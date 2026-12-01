"""渠道抽象：渠道只负责"收消息 / 发消息 / 标水位"，不参与决策。

为什么要有这层：
  核心逻辑（唤醒调度、去重、水位、回合执行）不该知道消息是从哪来的。
  一旦核心代码里出现 `if key.startswith("private:")` 或写死的端口号，
  这个系统就只能活在一个渠道里，换渠道等于重写。

  所以：核心只认 Channel 接口，具体渠道自己解释自己的字段。

新增一个渠道要做的事：实现下面三个方法 + 给出一个 id。
  · receive()     产出 Event（可以是阻塞队列、文件监听、HTTP 回调）
  · send(text)    发出去，返回 bool
  · mark_read(n)  标已读水位；没有"已读"概念的渠道给空实现
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Protocol


@dataclass
class Event:
    """一条进来的事件。核心只关心这三个字段。"""
    key: str            # 会话键，由渠道决定含义（渠道内唯一即可）
    ts: int             # 秒级时间戳
    text: str           # 内容
    reason: str = "event"   # event / timeout / manual


class Channel(Protocol):
    id: str

    def receive(self) -> Iterable[Event]:
        ...

    def send(self, key: str, text: str) -> bool:
        ...

    def mark_read(self, key: str, seq: int) -> None:
        ...


@dataclass
class LocalChannel:
    """本地渠道：内存队列 + 记录已发送内容。用于 demo、测试和本地交互。

    它同时也是"怎么实现一个渠道"的最小示例：
    没有网络、没有协议、没有状态机，只有三个方法。
    """
    id: str = "local"
    _inbox: list[Event] = field(default_factory=list)
    sent: list[tuple[str, str]] = field(default_factory=list)
    reads: dict = field(default_factory=dict)
    fail_send: bool = False     # 测试用：模拟发送失败

    def push(self, key: str, ts: int, text: str, reason: str = "event") -> None:
        self._inbox.append(Event(key=key, ts=ts, text=text, reason=reason))

    def receive(self) -> Iterable[Event]:
        # 一次性取空：渠道是"当前可读事件"的提供者，不做长驻循环
        pending = self._inbox
        self._inbox = []
        return pending

    def send(self, key: str, text: str) -> bool:
        if self.fail_send:
            return False
        self.sent.append((key, text))
        return True

    def mark_read(self, key: str, seq: int) -> None:
        self.reads[key] = seq


@dataclass
class EchoChannel(LocalChannel):
    """同上，但把发出去的内容打到标准输出。给人看的。"""
    id: str = "echo"

    def send(self, key: str, text: str) -> bool:
        ok = super().send(key, text)
        if ok:
            print("  → %s" % text)
        return ok
