"""模型接口：核心只依赖两个方法，不依赖任何 SDK。

设计取舍：
  这个仓库**不内置**对某家 API 的绑定。原因是换模型是常态，
  而"核心逻辑"不该因为换模型改动。实现一个 Model 只需要两个方法：

    respond(memory, user_text, now_ts) -> str     # 被动回一句
    proactive(memory) -> str                      # 主动开口（可以是空串）

下面两个实现：
  · RuleModel    确定性规则模型，不联网、不要 key —— 让仓库 clone 下来就能跑
  · CallableModel 把任意函数包成 Model —— 接真实模型时写这个适配器

接真实模型时建议：把 memory 渲染成一个固定前缀（档案 + 摘要 + 召回片段），
让前缀稳定命中缓存。前缀一变（比如档案大改），当天成本会明显上升。
"""
from __future__ import annotations

from typing import Callable, Protocol


class Model(Protocol):
    def respond(self, memory, user_text: str, now_ts: int) -> str:
        ...

    def proactive(self, memory) -> str:
        ...


class CallableModel:
    """把两个普通函数包成 Model。

        model = CallableModel(respond=my_llm, proactive=my_opener)
    """

    def __init__(self, respond: Callable, proactive: Callable | None = None):
        self._respond = respond
        self._proactive = proactive

    def respond(self, memory, user_text: str, now_ts: int) -> str:
        return self._respond(memory, user_text, now_ts)

    def proactive(self, memory) -> str:
        if self._proactive is None:
            return ""
        return self._proactive(memory)


class RuleModel:
    """确定性的规则模型：不联网、不用 key、同样的输入永远同样的输出。

    它演示三件事：
      · 回复前会检索记忆（所以第二天能提到第一天的事）
      · 记不住的事会说记不住（不硬编）
      · 能主动开口（从往事里挑一件没说完的事发问）

    它的"笨"是故意的：如果演示脚本靠模型随机性才能跑通，
    那不是一套能验证的系统。
    """

    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.calls = 0

    def respond(self, memory, user_text: str, now_ts: int) -> str:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("模型调用失败（注入）")

        text = user_text.strip()
        is_question = text.endswith(("？", "?"))

        # 陈述句：只做两件事——告诉对方记着 / 记下了。
        # 不拿它去检索别的句子（那会答非所问：你说爬山，它回"今天有点累"）。
        if not is_question:
            if memory.has_earlier(text, now_ts):
                return "嗯，这个我记着呢。"
            return "嗯，记下了。"

        # 问日期/身份这类——记忆里没有这种信息，就直接说不知道。
        # 不这么做的话，"今天几号"会被"今天有点累"撞上，看起来像在瞎编。
        if any(k in text for k in ("几号", "几点了", "现在几点", "星期几", "叫什么", "你是谁")):
            return "这个我不知道——我只记得你说过的事，没有日历，也没有身份卡。"

        hits = memory.recall(text, exclude=text)
        if hits:
            fact = hits[-1].replace("用户说：", "").strip()
            return "我记着这事——%s" % fact
        return "这个我没印象，我们有说过吗？"

    def proactive(self, memory) -> str:
        """从往事里挑一件"有后续"的事发问。

        优先级规则：带"打电话 / 加班 / 要去 / 想"的句子更可能有后续可问。
        """
        clauses: list[str] = []
        for s in memory.summaries:
            clauses.extend([c for c in s.split("；") if c.strip()])
        if not clauses:
            return ""

        def score(c: str) -> int:
            return sum(2 for k in ("打电话", "加班", "要去", "想") if k in c)

        clauses.sort(key=score, reverse=True)
        best = clauses[0]
        if score(best) == 0:
            return ""
        fact = best.replace("用户说：", "").strip()
        return "对了，你之前说「%s」——后来怎么样了？" % fact
