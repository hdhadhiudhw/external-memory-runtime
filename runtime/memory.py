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


def _norm_fact(s: str) -> str:
    """把"同一条事实"的两种写法归成一个键。

    摘要里的条目带"用户说："前缀，原文里没有；末尾还可能差一个标点。
    只做这一层规范化，不去标点以外的语义——过度的模糊匹配会把两件事并成一件。
    """
    s = re.sub(r"^(用户说|他说|她说)[：:]\s*", "", s.strip())
    return s.strip(" ；。，,.")


def _summary_text(s) -> str:
    """摘要可能是新结构（dict）也可能是旧数据（str）。读的时候统一成文本。"""
    if isinstance(s, dict):
        return str(s.get("text") or "")
    return str(s)


@dataclass
class Memory:
    profile: dict = field(default_factory=dict)
    # 2026-12-01：从 list[str] 改成 list[dict]，为了 provenance。
    # 每条摘要记：text / covered_seq（覆盖了哪几条）/ model（谁压的）/ day（第几天压的）。
    # covered_seq 是锚点：有它才能回溯"这句话从哪来"，才能换摘要器重算，
    # 才能在漂移时对账。没有它，摘要就是一段不可审计的文本。
    summaries: list[dict] = field(default_factory=list)
    raw: list[dict] = field(default_factory=list)

    raw_limit: int = 12        # 原文保留条数，超出触发压缩
    compact_chunk: int = 8     # 每次压缩每组的条数，避免一次压太多
    keep_recent: int = 4       # 压完之后仍保留的近端原文条数（给 recall 用）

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

        covered = [m["seq"] for m in pending]
        self.summaries.append({
            "text": summary,
            "covered_seq": covered,          # 锚点：这段摘要覆盖了哪几条
            "model": getattr(self.summarizer, "__name__", "custom"),
            "day": self.compact_count + 1,   # 第几次压缩（跨天时可换成真实日期）
        })
        self.compact_count += 1

        # 只推进到"这次真正纳入摘要的最后一条"
        self.watermark_seq = max(covered)
        # 已纳入摘要的记录从缓冲里删除，但保留最近 keep_recent 条做近端上下文：
        # 2026-12-01 修：以前这里会把 raw 清空，导致"原文只留最近 N 条"名不副实，
        # 压缩后近端 recall 只能靠摘要，等于把"可查"降成"只记得大意"。
        unprocessed = [m for m in self.raw if m["seq"] > self.watermark_seq]
        covered_raw = [m for m in self.raw if m["seq"] <= self.watermark_seq]
        tail = covered_raw[-self.keep_recent:] if self.keep_recent > 0 else []
        self.raw = tail + unprocessed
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

        # 候选带上来源：压缩后"最近 keep_recent 条原文"同时也在这条摘要的
        # covered_seq 里，同一条事实会有两份（摘要的概括 + 原文）。
        # 2026-12-01（P6）：按规范化文本去重，重复时优先返回原文那条
        #（更具体、可核对），否则一次 limit=3 的召回会被同一件事占掉两格。
        clauses: list[tuple[str, str]] = []
        for s in self.summaries:
            for c in _summary_text(s).split("；"):
                if c.strip():
                    clauses.append(("summary", c))
        clauses.extend(("raw", m["text"]) for m in self.raw)

        scored = []
        for kind, s in clauses:
            # 2026-12-01 修（P4）：只排除"当前这一条"，用整句相等。
            # 以前这里还有 `query in s or s in query`，本意是挡"自己检到自己"，
            # 代价是：候选句是查询的子串时被误杀——"明天要去体检" 召不回
            # "明天要去体检吗？"。而引擎在调用前已经把当前消息写进 raw，
            # 真正挡自己的是 exclude，不是子串规则。
            if s == exclude:
                continue
            hit = q & self._content_chars(s)
            if len(hit) >= 2 and (qb & self._bigrams(s)):
                scored.append((len(hit), kind, s))

        # 同一条事实只留一条：分数最高的那一组里，原文优先于摘要。
        best: dict[str, tuple[int, int, str]] = {}
        for score, kind, s in scored:
            key = _norm_fact(s)
            rank = (score, 1 if kind == "raw" else 0)
            cur = best.get(key)
            if cur is None or rank > (cur[0], 1 if cur[1] == "raw" else 0):
                best[key] = (score, kind, s)
        ordered = sorted(best.values(), key=lambda x: x[0])
        return [s for _, _, s in ordered[-limit:]]

    def has_earlier(self, text: str, ts: int) -> bool:
        """这条话是不是"之前就记过"（时间更早的同样/包含它的记录）。"""
        t = text.strip()
        if not t:
            return False
        for m in self.raw:
            if m["ts"] < ts and (t in m["text"] or m["text"] in t):
                return True
        for c in self.summaries:
            if t in _summary_text(c):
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
            "keep_recent": self.keep_recent,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Memory":
        m = cls()
        m.profile = data.get("profile") or {}
        m.summaries = [s if isinstance(s, dict) else
                       {"text": str(s), "covered_seq": [], "model": "legacy", "day": 0}
                       for s in (data.get("summaries") or [])]
        m.raw = data.get("raw") or []
        m.watermark_seq = data.get("watermark_seq") or 0
        m.compact_count = data.get("compact_count") or 0
        m._seq = data.get("_seq") or 0
        m.raw_limit = data.get("raw_limit", m.raw_limit)
        m.compact_chunk = data.get("compact_chunk", m.compact_chunk)
        m.keep_recent = data.get("keep_recent", m.keep_recent)
        return m
