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

    joined = "".join(s["text"] for s in m.summaries)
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


def test_raw_keeps_recent_tail_after_compaction():
    """压缩后必须保留最近 keep_recent 条原文。

    2026-12-01 修：以前压缩会把 raw 清空，`raw_limit=6` 加 7 条后 raw == 0，
    与"原文只留最近 N 条"的说明不一致，近端 recall 只能靠摘要。
    """
    m = Memory(raw_limit=6, compact_chunk=8, keep_recent=4)
    for i in range(6):
        m.add(i, "user", "事%d" % i)
    m.add(6, "user", "第七件")
    assert m.compact_count == 1
    assert len(m.raw) == 4, "压缩后应保留 4 条近端原文，实际 %d" % len(m.raw)
    # 保留的必须真的是"最近"那几条
    assert [r["text"] for r in m.raw] == ["事3", "事4", "事5", "第七件"]


def test_unprocessed_records_are_never_summarized_twice():
    """晚到的记录仍在缓冲里等下一轮；已经进过摘要的不会二次进摘要。"""
    m = Memory(raw_limit=3, compact_chunk=8, keep_recent=2)
    m.add(100, "user", "A")
    m.add(200, "user", "B")
    m.add(150, "user", "C")
    m.add(300, "user", "D")
    covered = [s for s in m.summaries for s in s["covered_seq"]]
    assert len(covered) == len(set(covered)), "同一条记录被摘要了两次"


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


def test_summary_carries_provenance():
    """摘要必须记下覆盖了哪几条、谁压的、第几次压——否则不可审计、不可重算。"""
    m = Memory(raw_limit=2, compact_chunk=8, keep_recent=0)
    for i in range(3):
        m.add(i, "user", "m%d" % i)
    s = m.summaries[0]
    assert isinstance(s, dict)
    assert s["covered_seq"] == [1, 2, 3]
    assert s["model"]
    assert s["day"] == 1
    assert s["text"]


def test_legacy_string_summaries_still_load():
    """旧的状态文件里摘要是字符串，读进来要自动升级成记录，不能崩。"""
    m = Memory.from_dict({"summaries": ["用户说：旧数据"], "raw": [], "_seq": 3})
    assert m.summaries[0]["text"] == "用户说：旧数据"
    assert m.summaries[0]["model"] == "legacy"
    # 查询句不能是摘要的子串（否则会被"排除自己"挡掉）
    # 查询句要共享一个二元组（"旧数"），否则只共享单字，召回本来就该是空的
    assert m.recall("旧数据还在吗") == ["用户说：旧数据"]


def test_exact_restatement_is_recallable():
    """事实还在原文里（没被压缩过）时，用原话复述去问，必须能召回。

    2026-12-01（P4）：以前 recall 里有一条 `query in s or s in query` 的跳过规则，
    导致"明天要去体检"召不回"明天要去体检吗？"——同一条事实能不能被想起来，
    取决于它有没有被压缩过。这条测试钉住的就是这件事。
    """
    m = Memory()
    m.raw = [{"seq": 1, "ts": 1, "role": "user", "text": "明天要去体检"}]
    assert m.recall("明天要去体检吗？") == ["明天要去体检"]


def test_exclude_only_drops_the_current_message():
    """exclude 只该排除"当前这条"，不该靠子串猜。"""
    m = Memory()
    m.raw = [{"seq": 1, "ts": 1, "role": "user", "text": "明天要去体检"}]
    assert m.recall("明天要去体检", exclude="明天要去体检") == []
    assert m.recall("明天要去体检", exclude="") == ["明天要去体检"]


def test_restatement_still_recallable_after_compaction():
    """压缩后（原话进了摘要）用原话复述去问，同样要能召回——两条路径结果必须一致。"""
    m = Memory(raw_limit=2, keep_recent=0)
    for i in range(3):
        m.add(i, "user", "明天要去体检")
    assert m.raw == []
    assert m.recall("明天要去体检吗？")


def test_recall_does_not_return_the_same_fact_twice():
    """P1 保留的近端原文，同时也在最新摘要的 covered_seq 里——召回不能因此重复。

    2026-12-01（P6）：以前同一条事实会占掉两个召回位（摘要一条 + 原文一条），
    用户看到的是"它翻来覆去就提那一件事"。
    """
    m = Memory(raw_limit=6, keep_recent=4)
    for i in range(6):
        m.add(i, "user", "事%d" % i)
    m.add(6, "user", "第七件")
    hits = m.recall("第七件那件事后来怎么样了")
    assert len(hits) >= 1
    normalized = [h.replace("用户说：", "").strip(" ；。") for h in hits]
    assert len(set(normalized)) == len(normalized), "同一条事实被返回了两次：%r" % (hits,)


def test_recall_prefers_the_verbatim_copy_over_the_summary():
    """重复时优先给原文那条（更具体、可核对），不要给摘要里的概括。"""
    m = Memory()
    m.summaries = [{"text": "用户说：明天要去体检", "covered_seq": [1], "model": "x", "day": 1}]
    m.raw = [{"seq": 2, "ts": 2, "role": "user", "text": "明天要去体检"}]
    hits = m.recall("明天要去体检吗？")
    assert hits == ["明天要去体检"], hits
