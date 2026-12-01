"""回合执行的不变量：状态码语义、失败不假装成功、待办补处理。"""
import os

import pytest

from runtime.channel import LocalChannel
from runtime.engine import Runtime
from runtime.model import RuleModel


class StubModel:
    def __init__(self, reply="好的", raise_on_call=False, opener=""):
        self.reply = reply
        self.raise_on_call = raise_on_call
        self.opener = opener

    def respond(self, memory, user_text, now_ts):
        if self.raise_on_call:
            raise RuntimeError("boom")
        return self.reply

    def proactive(self, memory):
        return self.opener


def make_rt(model=None, state_path=None, fail_send=False):
    return Runtime(LocalChannel(fail_send=fail_send),
                   model or StubModel(),
                   state_path=state_path)


def test_first_turn_replies():
    rt = make_rt()
    r = rt.turn(1000, "c1", "你好")
    assert r.status == "replied"
    assert r.reply == "好的"
    assert rt.sched.stats()["delivered"] == 1


def test_identical_message_is_skipped_not_deferred():
    rt = make_rt()
    rt.turn(1000, "c1", "在吗")
    r = rt.turn(1010, "c1", "在吗")
    assert r.status == "skipped"
    assert rt.pending == []


def test_different_message_in_window_is_deferred():
    rt = make_rt()
    rt.turn(1000, "c1", "第一句")
    r = rt.turn(1010, "c1", "第二句")
    assert r.status == "deferred"
    assert len(rt.pending) == 1


def test_deferred_message_is_recorded_only_when_drained():
    """被挡下时不写记忆；补处理时才写，且只写一次。"""
    rt = make_rt()
    rt.turn(1000, "c1", "第一句")
    rt.turn(1010, "c1", "第二句")

    def texts():
        return [m["text"] for m in rt.mem.raw if m["role"] == "user"]

    assert "第二句" not in texts()

    results = rt.drain(1200)
    assert [x.status for x in results] == ["replied"]
    assert texts().count("第二句") == 1


def test_drain_advances_past_the_dedupe_window():
    """如果重放时用原始时间戳，会一直落在窗口内，无限 deferred。"""
    rt = make_rt()
    rt.turn(1000, "c1", "A")
    rt.turn(1010, "c1", "B")
    results = rt.drain(1010)
    assert len(results) == 1
    assert results[0].status == "replied"
    assert rt.pending == []


def test_model_exception_is_failed_and_not_delivered():
    rt = make_rt(StubModel(raise_on_call=True))
    r = rt.turn(1000, "c1", "会失败")
    assert r.status == "failed"
    assert rt.sched.stats()["delivered"] == 0
    assert "c1" not in rt.sched.last_wake_ts


def test_send_failure_is_failed_and_not_delivered():
    rt = make_rt(fail_send=True)
    r = rt.turn(1000, "c1", "发不出去")
    assert r.status == "failed"
    assert rt.sched.stats()["delivered"] == 0


def test_failed_turn_does_not_block_the_retry():
    """失败没有推进 last_wake_ts，所以马上重试应当被允许。"""
    rt = make_rt(StubModel(raise_on_call=True))
    rt.turn(1000, "c1", "会失败")
    rt.model = StubModel(reply="这次成了")
    r = rt.turn(1001, "c1", "这次成了")
    assert r.status == "replied"


def test_mark_read_tracks_processed_events():
    rt = make_rt()
    rt.turn(1000, "c1", "一")
    assert rt.channel.reads["c1"] == 1
    rt.turn(2000, "c1", "二")
    assert rt.channel.reads["c1"] == 2


def test_proactive_sends_opener():
    rt = make_rt(StubModel(opener="你昨天说要早睡"))
    r = rt.proactive(1000, "c1")
    assert r.status == "replied"
    assert r.reply == "你昨天说要早睡"


def test_proactive_with_nothing_to_say_is_skipped():
    rt = make_rt(StubModel(opener=""))
    r = rt.proactive(1000, "c1")
    assert r.status == "skipped"
    assert rt.sched.stats()["delivered"] == 0


def test_state_survives_restart(tmp_path):
    path = str(tmp_path / "state.json")
    rt1 = make_rt(state_path=path)
    rt1.turn(1000, "c1", "这条先落盘")
    rt1.save()

    rt2 = make_rt(state_path=path)
    assert rt2.sched.stats()["delivered"] == 1
    r = rt2.turn(1001, "c1", "这条先落盘")
    assert r.status != "replied"
    assert rt2.sched.stats()["delivered"] == 1


def test_pump_consumes_channel_inbox():
    rt = make_rt()
    rt.channel.push("c1", 1000, "一")
    rt.channel.push("c1", 2000, "二")
    results = rt.pump()
    assert [r.status for r in results] == ["replied", "replied"]
    assert rt.channel.receive() == []


def test_rule_model_recalls_across_compaction():
    """端到端：真模型之外的那条路径也要能召回。"""
    rt = Runtime(LocalChannel(), RuleModel())
    rt.turn(9 * 3600, "c1", "晚上想给老同学打个电话")
    for i in range(rt.mem.raw_limit + 2):
        rt.mem.add(10 * 3600 + i * 60, "user", "手头有点事，晚点说")
    r = rt.turn(86400 + 9 * 3600, "c1", "我昨天是不是说要给老同学打电话？")
    assert "老同学" in r.reply
