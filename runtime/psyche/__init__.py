""" psyche 层：把"它现在怎么样"从人格里切出来。

三层分工（这个包存在的理由）：

    memory    它记得什么        —— 稳定、可复核、与人格无关
    scheduler 它什么时候该开口  —— 时段、去重、投递语义
    psyche    它现在是什么状态  —— 心情 / 冲动 / 关系量，以及这些量约束什么行为

设计约束（来自需求文档，逐条对应）：

  1. `step()` 是纯函数：同一状态 + 同一事件 + 同一时间，结果必须逐字节一致。
     压测、回放、归因全靠这一条。
  2. 数值不带人格：所有阈值都是"默认值 + 人格可覆盖"，人格只决定落点。
  3. 每个状态量必须能改变至少一个行为 —— 否则它只是面板上的数字。
  4. 没有位置的东西不许悄悄丢：写进 `unmapped()`。

这个包不读文件、不联网、不 import 任何第三方库。
"""
from __future__ import annotations

from .state import Event, Psyche, Trigger, render, step, triggers, unmapped

__all__ = ["Event", "Psyche", "Trigger", "step", "triggers", "render", "unmapped"]
