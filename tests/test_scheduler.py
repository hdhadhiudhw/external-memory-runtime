"""调度的不变量：夜间门、去重、以及"没送到不算说过"。"""
from runtime.scheduler import Scheduler


def _ts(hour: int, minute: int = 0) -> int:
    """第 0 天某时刻的时间戳。"""
    return hour * 3600 + minute * 60


def test_night_gate_blocks_silent_night():
    s = Scheduler()
    assert s.night_gate(_ts(23), has_new_message=False)
    assert s.night_gate(_ts(3), has_new_message=False)


def test_night_gate_allows_when_there_is_a_new_message():
    s = Scheduler()
    assert not s.night_gate(_ts(23), has_new_message=True)


def test_daytime_is_never_blocked():
    s = Scheduler()
    assert not s.night_gate(_ts(14), has_new_message=False)


def test_dedupe_window():
    s = Scheduler(dedupe_window_s=60)
    s.deliver("c1", 1000)
    assert s.dedupe("c1", 1030)
    assert not s.dedupe("c1", 1061)


def test_dedupe_is_per_key():
    s = Scheduler()
    s.deliver("c1", 1000)
    assert not s.dedupe("c2", 1010)


def test_timeout_bypasses_dedupe():
    """定时心跳本来就可能落在窗口内，绕过去重。"""
    s = Scheduler()
    s.deliver("c1", 1000)
    should, why = s.decide("c1", 1010, "timeout")
    assert should, why


def test_failed_delivery_does_not_advance_state():
    """核心语义：没送到不许记成"说过了"。"""
    s = Scheduler()
    res = s.deliver("c1", 1000, ok=False)
    assert res["delivered"] is False
    assert "c1" not in s.last_wake_ts
    assert s.stats()["delivered"] == 0
    assert s.stats()["attempts"] == 0
    assert s.stats()["skipped"] == 1


def test_delivered_counts_only_success():
    s = Scheduler()
    s.deliver("c1", 1000, ok=False)
    s.deliver("c1", 2000, ok=True)
    assert s.stats() == {"delivered": 1, "skipped": 1, "attempts": 1}


def test_roundtrip():
    s = Scheduler(dedupe_window_s=30, night_start=23, night_end=7)
    s.deliver("c1", 1000)
    back = Scheduler.from_dict(s.to_dict())
    assert back.last_wake_ts == s.last_wake_ts
    assert back.dedupe_window_s == 30
    assert back.night_start == 23
