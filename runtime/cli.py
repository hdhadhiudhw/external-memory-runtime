"""命令行入口。

    python -m runtime demo            # 六项自检（合成数据，不需要任何外部服务）
    python -m runtime demo --full     # 带完整时间线
    python -m runtime init <目录>     # 建一个空实例
    python -m runtime init <目录> -g  # 带引导（三问），建"空白原型"
    python -m runtime chat            # 本地交互（先铺合成记忆，然后你说话）
    python -m runtime ask "问题"      # 只问一句
    python -m runtime export          # 导出记忆（JSON 到 stdout）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .channel import EchoChannel, LocalChannel
from .demo import DAY1, FILLER, run_all
from .engine import Runtime
from .model import RuleModel
from .state import atomic_write_json

def _force_utf8_output() -> None:
    """Windows 的默认控制台编码是 cp1252，打印中文/emoji 会 UnicodeEncodeError。

    为什么必须在进程启动时做：pytest 的 capsys 会替换 sys.stdout，
    进程内测试永远碰不到这条路径——本地全绿、CI 的 Windows 腿全红。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


_force_utf8_output()


GUIDED_QUESTIONS = [
    ("name", "你想让这个实例叫什么？"),
    ("remember", "它该记住你什么？"),
    ("boundaries", "哪些事不许提？（逗号分隔，留空表示不设限）"),
]


def _interactive_runtime(state_path: str | None = None,
                         echo: bool = False) -> Runtime:
    # 铺记忆时用静默渠道，避免把"嗯，记下了"当成对话内容打出来
    rt = Runtime(LocalChannel(), RuleModel(), state_path=state_path)
    if not rt.mem.summaries:
        for ts, text in DAY1:
            rt.turn(ts, "c1", text)
        base = DAY1[-1][0] + 600
        for i in range(rt.mem.raw_limit + 2):
            rt.mem.add(base + i * 60, "user", FILLER[i % 4])
    if echo:
        rt.channel = EchoChannel()
    return rt


# ---------------- 各子命令 ----------------

def cmd_demo(args) -> int:
    print("=" * 64)
    print("  离线自检：外部记忆运行时")
    print("  合成数据；不需要网络、API key、数据库")
    print("=" * 64)
    print()
    results = run_all(verbose=args.full)
    passed = 0
    for name, ok, detail in results:
        print("  %s %-16s %s" % ("✅" if ok else "❌", name, detail))
        passed += 1 if ok else 0
    print()
    print("  %d/%d 通过" % (passed, len(results)))
    print()
    return 0 if passed == len(results) else 1


def _guided_profile(ask=None) -> dict:
    """三问，生成一张空卡。

    这三个问题来自 ETHICS 的第一条落地方式：
    实例的身份、要记住的事、不许提的边界，都由使用者自己填，
    仓库不预置任何人的经历、关系或偏好。
    """
    if ask is None:
        ask = input
    print()
    print("  建一个空白实例。三个问题，都可以留空。")
    print("  （这些答案只写进你本地这个实例，仓库里没有任何预置人格）")
    print()
    answers = {}
    for i, (key, q) in enumerate(GUIDED_QUESTIONS, 1):
        try:
            answers[key] = ask("  %d/3 %s " % (i, q)).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            answers[key] = ""
        if not answers[key]:
            print("        （留空）")

    profile: dict = {}
    if answers.get("name"):
        profile["name"] = answers["name"]
    if answers.get("remember"):
        profile["remember"] = answers["remember"]
    if answers.get("boundaries"):
        items = [s.strip() for s in re.split(r"[，,、;；]", answers["boundaries"])]
        profile["boundaries"] = [s for s in items if s]
    return profile


def cmd_init(args) -> int:
    d = args.dir
    os.makedirs(d, exist_ok=True)
    state = os.path.join(d, "state.json")
    if os.path.exists(state):
        print("已存在：%s（不覆盖）" % state)
        return 1

    profile = _guided_profile() if args.guided else {}
    atomic_write_json(state, {"memory": {"profile": profile}, "scheduler": {}})

    print()
    print("已创建实例目录：%s" % os.path.abspath(d))
    print("  state.json   —— 运行状态（记忆 + 调度）")
    if profile:
        print("  空卡已写入：%s" % ", ".join(sorted(profile)))
    print()
    print("下一步：")
    print("  python -m runtime chat --state \"%s\"" % state)
    print("  边界与允许范围见 ETHICS.md")
    return 0


def cmd_chat(args) -> int:
    rt = _interactive_runtime(args.state, echo=True)
    print()
    print("=== 本地交互（输入 /q 退出）===")
    if rt.mem.profile:
        print("  档案：%s" % json.dumps(rt.mem.profile, ensure_ascii=False))
    if rt.mem.summaries:
        print("  摘要：%s" % "；".join(rt.mem.summaries)[:120])
    opener = rt.proactive(86400 + 9 * 3600, "c1")
    if opener.status != "replied":
        print("  （它这会儿没什么想说的）")
    print()
    ts = 86400 + 9 * 3600
    while True:
        try:
            q = input("  你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            continue
        if q in ("/q", "/quit", "exit", "quit"):
            break
        ts += 61
        rt.turn(ts, "c1", q)
        if args.state:
            rt.save()
    print("  （结束）")
    return 0


def cmd_ask(args) -> int:
    rt = _interactive_runtime(args.state)
    r = rt.turn(86400 + 9 * 3600 + 61, "c1", args.question)
    print("  你 > %s" % args.question)
    print("  它 > %s" % (r.reply or "（没有回复：%s）" % r.reason))
    return 0 if r.status == "replied" else 1


def cmd_export(args) -> int:
    """把记忆原样导出成 JSON —— 记忆归使用者本人，随时可带走。"""
    if not args.state or not os.path.exists(args.state):
        print("需要 --state 指向一个存在的 state.json", file=sys.stderr)
        return 2
    rt = Runtime(LocalChannel(), RuleModel(), state_path=args.state)
    print(json.dumps(rt.mem.to_dict(), ensure_ascii=False, indent=2))
    return 0


# ---------------- 入口 ----------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="runtime", description="外部记忆运行时")
    sub = p.add_subparsers(dest="cmd")

    d = sub.add_parser("demo", help="跑六项自检")
    d.add_argument("--full", action="store_true", help="打印完整时间线")
    d.set_defaults(func=cmd_demo)

    i = sub.add_parser("init", help="建一个空实例目录")
    i.add_argument("dir")
    i.add_argument("-g", "--guided", action="store_true", help="三问引导，生成空卡")
    i.set_defaults(func=cmd_init)

    c = sub.add_parser("chat", help="本地交互")
    c.add_argument("--state", default=None)
    c.set_defaults(func=cmd_chat)

    a = sub.add_parser("ask", help="问一句")
    a.add_argument("question")
    a.add_argument("--state", default=None)
    a.set_defaults(func=cmd_ask)

    e = sub.add_parser("export", help="导出记忆（JSON）")
    e.add_argument("--state", default=None)
    e.set_defaults(func=cmd_export)

    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
