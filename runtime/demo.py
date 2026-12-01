"""离线演示：五项检查。合成数据，不联网、不用 key、不需要任何外部服务。

    python -m runtime demo          # 一屏结论
    python -m runtime demo --full   # 带完整时间线

每项检查都对应一条不变量。如果哪天真把代码改坏了，这里会红。
"""
from __future__ import annotations

import os
import tempfile

from .channel import LocalChannel
from .engine import Runtime
from .model import RuleModel

DAY1 = [
    (9 * 3600 + 18 * 60, "早上出门忘带伞了"),
    (12 * 3600 + 40 * 60, "中午吃了碗牛肉面"),
    (16 * 3600 + 5 * 60, "下午开会开到六点"),
    (21 * 3600 + 5 * 60, "晚上想给老同学打个电话"),
]
DAY2_TS = 86400 + 9 * 3600
FILLER = ["手头有点事，晚点说", "刚吃完饭", "在等个电话", "今天有点累"]


def _rt(fail_times: int = 0, state_path: str | None = None,
        verbose: bool = False, fail_send: bool = False) -> Runtime:
    channel = LocalChannel(fail_send=fail_send)
    return Runtime(channel, RuleModel(fail_times=fail_times),
                   state_path=state_path, verbose=verbose)


def _seed(rt: Runtime) -> None:
    """铺满 Day1，并把原文撑过上限以触发压缩。"""
    for ts, text in DAY1:
        rt.turn(ts, "c1", text)
    base = DAY1[-1][0] + 600
    for i in range(rt.mem.raw_limit + 2):
        rt.mem.add(base + i * 60, "user", FILLER[i % 4])


# ---------------- 五项检查 ----------------

def check_cross_day(verbose: bool) -> tuple[bool, str]:
    """记忆压缩之后，第二天还能召回；没发生过的事要承认没印象。"""
    rt = _rt(verbose=verbose)
    _seed(rt)

    ok_compact = rt.mem.compact_count >= 1 and bool(rt.mem.summaries)

    r1 = rt.turn(DAY2_TS, "c1", "我昨天是不是说要给老同学打电话？")
    r2 = rt.turn(DAY2_TS + 120, "c1", "出门忘带什么了？")
    r3 = rt.turn(DAY2_TS + 240, "c1", "上周买的那只股票怎么样？")

    ok = (ok_compact
          and "老同学" in r1.reply
          and "伞" in r2.reply
          and "没印象" in r3.reply)
    detail = "压缩 %d 次｜换说法：%s｜问没有的：%s" % (
        rt.mem.compact_count, (r2.reply or "（无）")[:20], (r3.reply or "（无）")[:12])
    return ok, detail


def check_dedupe(verbose: bool) -> tuple[bool, str]:
    """同一条消息连发三次，只应处理一次。"""
    rt = _rt(verbose=verbose)
    base = 86400 + 10 * 3600
    got = [rt.turn(base + i, "c1", "在吗").status for i in range(3)]
    return got == ["replied", "skipped", "skipped"], "3 次消息 → %s" % got


def check_failure(verbose: bool) -> tuple[bool, str]:
    """模型报错时不许假装成功：不计 delivered。"""
    rt = _rt(fail_times=99, verbose=verbose)
    r = rt.turn(86400 + 11 * 3600, "c1", "这条会失败")
    ok = r.status == "failed" and rt.sched.stats()["delivered"] == 0
    return ok, "模型报错 → %s，delivered=%d" % (r.status, rt.sched.stats()["delivered"])


def check_send_failure(verbose: bool) -> tuple[bool, str]:
    """渠道发不出去，同样不计 delivered —— 没送到 ≠ 说过了。"""
    rt = _rt(verbose=verbose, fail_send=True)
    r = rt.turn(86400 + 11 * 3600 + 30, "c1", "发不出去的一条")
    ok = r.status == "failed" and rt.sched.stats()["delivered"] == 0
    return ok, "发送失败 → %s，delivered=%d" % (r.status, rt.sched.stats()["delivered"])


def check_restart(verbose: bool) -> tuple[bool, str]:
    """落盘 → 重开进程 → 去重仍然生效。"""
    fd, path = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    os.unlink(path)
    try:
        ts = 86400 + 12 * 3600
        rt1 = _rt(state_path=path, verbose=verbose)
        rt1.turn(ts, "c1", "这条先落盘，然后进程死掉")
        rt1.save()
        before = rt1.sched.stats()["delivered"]

        rt2 = _rt(state_path=path, verbose=verbose)
        r = rt2.turn(ts + 1, "c1", "这条先落盘，然后进程死掉")
        after = rt2.sched.stats()["delivered"]
        ok = r.status != "replied" and after == before
        return ok, "重开后 delivered=%d（重开前 %d），同一条消息不再唤醒" % (after, before)
    finally:
        for p in (path, path + ".prev", path + ".tmp"):
            if os.path.exists(p):
                os.unlink(p)


def check_deferred(verbose: bool) -> tuple[bool, str]:
    """被去重挡下的不同内容要进待办，窗口过后补处理 —— 挡一次不等于丢一条。"""
    rt = _rt(verbose=verbose)
    base = 86400 + 13 * 3600
    rt.turn(base, "c1", "我明天要去体检")
    r = rt.turn(base + 10, "c1", "顺便问一下体检要不要空腹？")
    ok_deferred = r.status == "deferred" and len(rt.pending) == 1

    results = rt.drain(base + 200)
    ok = ok_deferred and len(results) == 1 and results[0].status == "replied"
    return ok, "挡下 → %s；补处理 → %s" % (
        r.status, [x.status for x in results])


CHECKS = [
    ("记忆与跨天召回", check_cross_day),
    ("重复消息去重", check_dedupe),
    ("失败不假装成功", check_failure),
    ("发不出去不算说过", check_send_failure),
    ("重启后去重仍生效", check_restart),
    ("被挡事件会补处理", check_deferred),
]


def run_all(verbose: bool = False) -> list[tuple[str, bool, str]]:
    return [(name, *fn(verbose)) for name, fn in CHECKS]
