"""分层记忆：档案 / 往事（摘要） / 原文。

三层职责：
  · profile   —— 永不压缩，只增不改（"它是谁、在意什么"）
  · summaries —— 压缩时生成，保留要点
  · raw       —— 只留最近 N 条全文，超出触发压缩

核心不变量（这个模块存在的理由）：
  1. 先落摘要，再推进水位。顺序反了，压完就等于没发生过。
  2. 水位记"记录序号"，不记"时间戳"。
     同一秒可以有多条消息，消息还可能晚到（时间早于已处理过的）。
     拿 ts 当进度，会把"ts 不比自己大"的记录永远排除在摘要之外，然后删掉——真的丢。
  3. 只推进到"这次真正纳入摘要的最后一条"，不推进到"现在"。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

# 摘要器：把一批消息压成一句话。默认实现是规则式的，保证离线可复现。
Summarizer = Callable[[list[dict]], str]


def default_summarizer(msgs: list[dict]) -> str:
    """确定性的"摘要"：把每条用户消息压成一句短事实。

    生产环境这里换成一个模型调用即可（见 Runtime.summarizer）。
    注意：压缩是有损的——这正是"压缩前必须先落摘要"的原因。
    """
    facts = []
    for m in msgs:
        if m["role"] != "user":
            continue
        t = m["text"].strip()
        if not t:
            continue
        facts.append("用户说：%s" % t[:24])
    uniq = list(dict.fromkeys(facts))[:8]
    return "；".join(uniq) if uniq else "（这段没什么要紧的）"


@dataclass
class Memory:
    profile: dict = field(default_factory=dict)
    summaries: list[str] = field(default_factory=list)
    raw: list[dict] = field(default_factory=list)

    raw_limit: int = 12        # 原文保留条数，超出触发压缩
    compact_chunk: int = 8     # 每次压缩每组的条数，避免一次压太多

    # 水位：已纳入摘要的最大记录序号
    watermark_seq: int = 0
    compact_count: int = 0

    _seq: int = 0
    summarizer: Summarizer = default_summarizer

    # ---------- 写入 ----------
    def add(self, ts: int, role: str, text: str) -> dict:
        self._seq += 1
        rec = {"seq": self._seq, "ts": ts, "role": role, "text": text}
        self.raw.append(rec)
        if len(self.raw) > self.raw_limit:
            self.compact()
        return rec

    # ---------- 压缩 ----------
    def compact(self) -> str | None:
        # 加入顺序 = 消费进度；不看时间先后。
        pending = [m for m in self.raw if m["seq"] > self.watermark_seq]
        if not pending:
            return None

        chunk = self.compact_chunk
        lines = []
        for i in range(0, len(pending), chunk):
            lines.append(self.summarizer(pending[i:i + chunk]))
        summary = "；".join(x for x in lines if x)
        self.summaries.append(summary)
        self.compact_count += 1

        # 只推进到"这次真正纳入摘要的最后一条"
        self.watermark_seq = max(m["seq"] for m in pending)
        # 只删除已纳入摘要的记录；晚到的、同秒的都还在缓冲里等下一轮
        self.raw = [m for m in self.raw if m["seq"] > self.watermark_seq]
        return summary

    # ---------- 检索 ----------
    # 虚词表：只收单字虚词。
    # 别把"上/周/今/天/话"这类收进来——它们会误伤"晚上""周末""电话"，
    # 导致该召回的反而不召回。
    STOP = set("我你他她它的了是在有和就都也把被给个吗呢吧啊这那哪什么怎么想要能会去来说")

    @classmethod
    def _content_chars(cls, s: str) -> set:
        """取"有信息量的字"，去掉标点和高频虚词。

        为什么按字而不是按二元组：'打电话' 在两句里切分可能不同（打电/个电），
        二元组只重合一个就召不回来。按字命中更稳。
        """
        return {c for c in re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", s)
                if c not in cls.STOP}

    @staticmethod
    def _bigrams(t: str) -> set:
        t = re.sub(r"\s+", "", t)
        return {t[i:i + 2] for i in range(len(t) - 1)}

    def recall(self, query: str, exclude: str = "", limit: int = 3) -> list[str]:
        """按"内容字重合 + 至少一个共同二元组"召回，字重合阈值 2。

        为什么还要二元组：只看重合字，"午饭吃什么"会撞上"刚吃完饭"（饭、吃），
        "今天几号"会撞上"今天有点累"（今、天）。加一个二元组要求
        （吃了 / 今天）就能把"说的不是同一件事"挡掉。

        exclude：当前这条消息本身——否则会检索到自己，回复变成复读。
        """
        q = self._content_chars(query)
        qb = self._bigrams(query)
        if not q:
            return []

        clauses: list[str] = []
        for s in self.summaries:
            clauses.extend([c for c in s.split("；") if c.strip()])
        clauses.extend([m["text"] for m in self.raw])

        scored = []
        for s in clauses:
            if s == exclude or query in s or s in query:
                continue
            hit = q & self._content_chars(s)
            if len(hit) >= 2 and (qb & self._bigrams(s)):
                scored.append((len(hit), s))
        scored.sort(key=lambda x: x[0])
        return [s for _, s in scored[-limit:]]

    def has_earlier(self, text: str, ts: int) -> bool:
        """这条话是不是"之前就记过"（时间更早的同样/包含它的记录）。"""
        t = text.strip()
        if not t:
            return False
        for m in self.raw:
            if m["ts"] < ts and (t in m["text"] or m["text"] in t):
                return True
        for c in self.summaries:
            if t in c:
                return True
        return False

    # ---------- 观测 ----------
    def stats(self) -> dict:
        return {
            "profile": len(self.profile),
            "summaries": len(self.summaries),
            "raw": len(self.raw),
            "watermark_seq": self.watermark_seq,
            "compactions": self.compact_count,
        }

    # ---------- 持久化 ----------
    def to_dict(self) -> dict:
        return {
            "profile": self.profile,
            "summaries": self.summaries,
            "raw": self.raw,
            "watermark_seq": self.watermark_seq,
            "compact_count": self.compact_count,
            "_seq": self._seq,
            "raw_limit": self.raw_limit,
            "compact_chunk": self.compact_chunk,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Memory":
        m = cls()
        m.profile = data.get("profile") or {}
        m.summaries = data.get("summaries") or []
        m.raw = data.get("raw") or []
        m.watermark_seq = data.get("watermark_seq") or 0
        m.compact_count = data.get("compact_count") or 0
        m._seq = data.get("_seq") or 0
        m.raw_limit = data.get("raw_limit", m.raw_limit)
        m.compact_chunk = data.get("compact_chunk", m.compact_chunk)
        return m
