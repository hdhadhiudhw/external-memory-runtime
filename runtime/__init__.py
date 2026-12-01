"""一个长期运行的外部记忆运行时：事件驱动唤醒 + 分层记忆 + 可观测。

把"模型"当成一个无状态函数，把"它是谁 / 它记得什么 / 它什么时候开口"
全部放在模型外面。核心问题是：

    模型不变、参数不变，只换外部记忆与调度结构，行为能不能跨天保持一致？

这个仓库是那套结构的可运行、可测试的最小版本。
"""
from .channel import Channel, EchoChannel, Event, LocalChannel
from .engine import Runtime, TurnResult
from .memory import Memory, default_summarizer
from .model import CallableModel, Model, RuleModel
from .scheduler import Scheduler
from .state import atomic_write_json, load_json, load_json_or_prev

__version__ = "0.1.0"

__all__ = [
    "Channel", "EchoChannel", "Event", "LocalChannel",
    "Runtime", "TurnResult",
    "Memory", "default_summarizer",
    "CallableModel", "Model", "RuleModel",
    "Scheduler",
    "atomic_write_json", "load_json", "load_json_or_prev",
]
