"""生成架构图（docs/architecture.png）。

可重复生成：`python scripts/draw_arch.py`
不需要中文字体以外的任何依赖。
"""
from __future__ import annotations

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

W, H = 14.0, 7.6

INK = "#1e293b"
SUB = "#475569"
LINE = "#64748b"
BLUE = ("#eff6ff", "#bfdbfe")
GREEN = ("#ecfdf5", "#a7f3d0")
AMBER = ("#fffbeb", "#fde68a")
VIOLET = ("#f5f3ff", "#ddd6fe")
ROSE = ("#fff1f2", "#fecdd3")
SLATE = ("#f8fafc", "#cbd5e1")


def box(ax, x, y, w, h, title, sub="", colors=SLATE):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.06,rounding_size=0.14",
        linewidth=1.3, facecolor=colors[0], edgecolor=colors[1]))
    ax.text(x + w / 2, y + h - 0.30, title, ha="center", va="center",
            fontsize=12.5, fontweight="bold", color=INK)
    if sub:
        ax.text(x + w / 2, y + h / 2 - 0.14, sub, ha="center", va="center",
                fontsize=9, color=SUB, linespacing=1.75)


def arrow(ax, x1, y1, x2, y2, label="", color=LINE):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=15,
        linewidth=1.2, color=color, shrinkA=2, shrinkB=2))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.16, label, ha="center",
                va="bottom", fontsize=8.5, color=label and SUB)


def main():
    fig, ax = plt.subplots(figsize=(W, H), dpi=160)
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")

    ax.text(0.55, H - 0.55, "external-memory-runtime · 架构",
            fontsize=20, fontweight="bold", color=INK)
    ax.text(0.55, H - 1.00,
            "事件驱动唤醒 ＋ 分层记忆 ＋ 可观测　｜　单实例长期运行，纯标准库，无需外部服务",
            fontsize=10.5, color=SUB)

    # ---- 第一行：主链路 ----
    y1, h1 = 4.85, 1.30
    box(ax, 0.55, y1, 2.35, h1, "事件入口", "Channel.receive()\n渠道只负责收发", BLUE)
    box(ax, 3.55, y1, 2.55, h1, "调度决策", "夜间门 / 60s 去重\ntimeout 心跳绕过", AMBER)
    box(ax, 6.75, y1, 2.55, h1, "模型回合", "Model.respond()\n核心只依赖两个方法", VIOLET)
    box(ax, 9.95, y1, 2.35, h1, "渠道发送", "send() 返回 False\n→ failed，不计送达", GREEN)

    arrow(ax, 2.95, y1 + h1 / 2, 3.50, y1 + h1 / 2)
    arrow(ax, 6.15, y1 + h1 / 2, 6.70, y1 + h1 / 2)
    arrow(ax, 9.35, y1 + h1 / 2, 9.90, y1 + h1 / 2)

    # ---- 第二行：状态与观测 ----
    y2, h2 = 2.55, 1.45
    box(ax, 0.55, y2, 3.55, h2, "分层记忆 Memory",
        "档案（永不压缩）\n往事（只折叠）\n原文（可压缩）", ROSE)
    box(ax, 4.75, y2, 3.30, h2, "状态落盘 State",
        "tmp → flush → fsync\n→ .prev → os.replace", SLATE)
    box(ax, 8.70, y2, 3.60, h2, "可观测与验证",
        "全链路日志 / 每日体检\n56 个回归测试锁定口径", BLUE)

    # 记忆 ← 调度/模型（读写）
    ax.add_patch(FancyArrowPatch((4.30, y1), (3.10, y2 + h2),
                                 arrowstyle="-|>", mutation_scale=14,
                                 linewidth=1.1, color=LINE, linestyle="--"))
    ax.text(3.05, 4.42, "读写", fontsize=8.5, color=SUB, ha="right")
    ax.add_patch(FancyArrowPatch((8.02, y1), (6.60, y2 + h2),
                                 arrowstyle="-|>", mutation_scale=14,
                                 linewidth=1.1, color=LINE, linestyle="--"))
    ax.text(7.35, 4.42, "落盘", fontsize=8.5, color=SUB)
    # 发送结果 → 观测（竖线，避免压住文字）
    ax.add_patch(FancyArrowPatch((11.10, y1 - 0.04), (11.10, y2 + h2 + 0.04),
                                 arrowstyle="-|>", mutation_scale=13,
                                 linewidth=1.0, color=LINE, linestyle=":"))
    ax.text(11.20, 4.40, "日志", fontsize=8.5, color=SUB)

    # ---- 第三行：状态码 ----
    ax.text(0.55, 1.95, "回合状态码", fontsize=11, fontweight="bold", color=INK)
    codes = [
        ("replied", "真的送出去了", BLUE),
        ("skipped", "重复 / 夜间 / 无话可说", SLATE),
        ("deferred", "被挡下，进待办队列", AMBER),
        ("failed", "模型报错 / 发送失败", ROSE),
    ]
    for i, (name, desc, colors) in enumerate(codes):
        x = 0.55 + i * 3.30
        ax.add_patch(FancyBboxPatch((x, 1.05), 3.10, 0.70,
                                    boxstyle="round,pad=0.05,rounding_size=0.10",
                                    linewidth=1.0, facecolor=colors[0],
                                    edgecolor=colors[1]))
        ax.text(x + 0.18, 1.53, name, fontsize=10.5, fontweight="bold",
                color=INK, family="monospace")
        ax.text(x + 0.18, 1.26, desc, fontsize=8.5, color=SUB)

    ax.text(0.55, 0.55,
            "设计取舍：不追单轮回答更好，而是让“同一个模型 ＋ 外部记忆 ＋ 时间结构”在跨天尺度上保持一致行为。",
            fontsize=9.5, color=SUB)
    ax.text(0.55, 0.24,
            "六条不变量：水位记序号 · 先落摘要后推水位 · 只推进到已纳入的最后一条 · 被挡住≠不存在 · 没送到≠说过了 · 落盘要么新要么旧",
            fontsize=9, color=SUB)

    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "docs", "architecture.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    print("已生成：%s" % out)


if __name__ == "__main__":
    main()
