"""记忆的不变量：水位用序号不用时间；压缩不丢晚到的消息。"""
from runtime.memory import Memory


def test_compact_happens_when_raw_exceeds_limit():
    m = Memory(raw_limit=3, compact_chunk=8)
    for i in range(3):
        m.add(i, "user", "消息%d" % i)
    assert m.compact_count == 0
    m.add(3, "user", "消息3")
    assert m.compact_count == 1
    assert m.summaries


def test_late_arriving_message_is_not_lost():
    """时间更早的消息晚到，仍必须被纳入摘要，不能被静默丢掉。

    这是"水位不能用 ts"的原因：用 ts 当进度，这条会被永久排除在摘要之外，
    随后被 raw 清空，等于没发生过。
    """
    m = Memory(raw_limit=3, compact_chunk=8)
    m.add(100, "user", "A")
    m.add(200, "user", "B")
    m.add(150, "user", "C")     # 晚到：ts 比上一条小
    m.add(300, "user", "D")     # 触发压缩

    joined = "".join(m.summaries)
    for fact in ("A", "B", "C", "D"):
        assert fact in joined, "晚到的消息被丢了：%s" % fact


def test_watermark_advances_past_old_ts():
    """压缩后水位推进到"这次纳入摘要的最后一条序号"，与时间无关。"""
    m = Memory(raw_limit=2, compact_chunk=8)
    m.add(1000, "user", "A")
    m.add(2000, "user", "B")
    m.add(3000, "user", "C")
    assert m.compact_count >= 1
    assert m.watermark_seq == 3
    # 再插一条时间很老的记录：它序号更大，所以属于"未处理"，必须留在 raw 里
    m.add(1, "user", "D")
    assert any(r["text"] == "D" for r in m.raw)


def test_compaction_is_chunked_not_all_at_once():
    """一次压太多会让超出部分静默丢失；按块压，块数正确。"""
    m = Memory(raw_limit=5, compact_chunk=8)
    for i in range(5):
        m.add(i, "user", "m%d" % i)
    m.add(5, "user", "m5")
    assert m.compact_count == 1
    assert len(m.summaries) == 1        # 6 条 < 8，一块


def test_raw_only_keeps_unprocessed():
    m = Memory(raw_limit=2, compact_chunk=8)
    for i in range(3):
        m.add(i, "user", "m%d" % i)
    assert all(r["seq"] > m.watermark_seq for r in m.raw)


def test_stopwords_do_not_kill_useful_recall():
    """单字虚词表不能收"上/周/今/天"，否则"晚上"会被拆掉、召回变差。"""
    m = Memory()
    m.summaries = ["用户说：晚上想给老同学打个电话"]
    assert m.recall("晚上打电话的事")
    assert m.recall("给老同学打电话")


def test_recall_requires_shared_bigram():
    """"午饭吃什么" 不该被 "刚吃完饭" 召回（只共享单字）。"""
    m = Memory()
    m.summaries = ["用户说：刚吃完饭"]
    assert m.recall("午饭吃什么") == []


def test_recall_excludes_the_query_itself():
    """不排除自己，回复就会复读用户刚说的话。"""
    m = Memory()
    m.summaries = ["用户说：明天要去体检"]
    assert m.recall("明天要去体检", exclude="用户说：明天要去体检") == []


def test_has_earlier_detects_repeat():
    m = Memory()
    m.add(100, "user", "我明天要去体检")
    assert m.has_earlier("我明天要去体检", 200)
    assert not m.has_earlier("我明天要去体检", 50)


def test_roundtrip_keeps_watermark():
    m = Memory(raw_limit=2)
    for i in range(3):
        m.add(i, "user", "m%d" % i)
    back = Memory.from_dict(m.to_dict())
    assert back.watermark_seq == m.watermark_seq
    assert back.compact_count == m.compact_count
    assert back.summaries == m.summaries
