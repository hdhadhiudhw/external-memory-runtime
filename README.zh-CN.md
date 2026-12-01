# external-memory-runtime

English: [README.md](README.md)

一个长期运行的外部记忆运行时：**事件驱动唤醒 + 分层记忆 + 可观测**。

模型是无状态函数。这个仓库把"它是谁 / 它记得什么 / 它什么时候该开口"全部放在模型外面，
只解决一个问题：

> 模型不变、参数不变，只换外部记忆与调度结构，行为能不能跨天保持一致？

它**不是框架**，也**不是一个 Agent 产品**——它是三个失效模式的最小可测版本：记忆会丢、唤醒会吵、"我做了"不一定是真的。

纯标准库，无第三方依赖，**clone 下来就能跑，不需要网络、API key 或数据库**。

```bash
git clone <repo> && cd external-memory-runtime
python -m runtime demo          # 六项自检，全部用合成数据
python -m pytest                # 全量测试
python -m runtime init my-agent -g   # 三问，建一个空白实例
```

```
============================================================
  离线自检：外部记忆运行时
  合成数据；不需要网络、API key、数据库
============================================================

  ✅ 记忆与跨天召回        压缩 2 次｜换说法：我记着这事——早上出门忘带伞了
  ✅ 重复消息去重          3 次消息 → ['replied', 'skipped', 'skipped']
  ✅ 失败不假装成功        模型报错 → failed，delivered=0
  ✅ 发不出去不算说过      发送失败 → failed，delivered=0
  ✅ 重启后去重仍生效      重开后 delivered=1（重开前 1），同一条消息不再唤醒
  ✅ 被挡事件会补处理      挡下 → deferred；补处理 → ['replied']

  6/6 通过
```

![架构](docs/architecture.png)

---

## 这个仓库要解决的问题

大多数人用到的 Agent 是"你问，它答；关掉窗口，它什么都不记得"。
把它变成"有昨天"的东西，难点不在让单轮回答更聪明，而在三个地方：

1. **记忆会丢。** 上下文压满是常态。压缩本身是有损的，如果先删后写摘要，等于什么都没发生。
2. **它会吵。** 没有调度，它就只剩两种状态：一直醒着（贵），或者一直睡着（没用）。
3. **它说的"我做了"不一定是真的做了。** 模型报错、渠道发不出去，如果都记成"成功"，
   对外报的活跃度就是假的——而这类错误不会让程序崩溃，只会让数据变脏。

这个仓库是这三个问题的可运行、可测试的最小实现。

---

## 三层，一个契约

```
memory     它记得什么      —— 稳定、可复核、与人格无关
scheduler  它什么时候开口   —— 时段、去重、投递语义
psyche     它现在是什么状态 —— 心情 / 冲动 / 关系量，以及这些量禁止什么行为
```

`psyche` 是四个纯函数：`step()` 同样输入给同样输出（逐字节一致）；`triggers()` 把状态
变成**行为约束**（不是面板上的数字）；`render()` 输出固定的四段提示词；`unmapped()`
列出"故意不放进机制层"的东西。

所有阈值都是**人格可覆盖的默认值**；只有某个具体角色才解释得通的数值直接删掉、不迁移。
细节见 [`docs/psyche-rules.md`](docs/psyche-rules.md)。

## 六条不变量（核心都在这里，不在 prompt 里）

### 1. 水位记序号，不记时间

```python
# memory.py
pending = [m for m in self.raw if m["seq"] > self.watermark_seq]
```

同一秒可以有多条消息；消息还可能**晚到**（外部时间早于已处理的记录）。
拿 `ts` 当进度，这条会被永久排除在摘要之外，随后被清出 `raw`——**真的丢**。
`seq` 是加入顺序，天然单调。

### 2. 先落摘要，再推进水位

顺序反了，压完就等于没发生过。`compact()` 里写摘要和推水位是紧挨着的两步，中间不插任何可能抛异常的操作。

### 3. 只推进到"这次真正纳入摘要的最后一条"

不推进到"现在"。否则这次没进摘要的记录会被清掉。

### 4. 被挡住不等于不存在

```python
# engine.py
if not is_dup:
    self.pending.append(...)      # deferred：窗口过去后补处理
    return TurnResult("deferred")
return TurnResult("skipped")      # 逐字重复：真丢弃
```

去重挡下**不同内容**时必须进待办。否则去重就从"去噪"变成了"丢消息"。

### 5. `delivered` 语义：没送到 ≠ 说过了

```python
# scheduler.py
if not ok:
    self.skipped.append((ts, key, "投递失败"))
    return {"delivered": False, "reason": "投递失败"}
self.last_wake_ts[key] = ts       # 只有真送达才推进
```

模型报错、渠道发送失败，都不推进 `last_wake_ts`、不累加计数，也让下一次重试不被误挡。

### 2b. 摘要是一条记录，不是一段字符串

```python
# memory.py
{"text": "…", "covered_seq": [12, 13, 14], "model": "default_summarizer", "day": 3}
```

`covered_seq` 是锚点：这段摘要覆盖了哪几条记录。没有它就无法审计（"这句话从哪来"）、
无法重算（换更好的摘要器）、无法发现漂移。裸字符串和一段悄悄跑偏的文本没有区别。

压缩时还会保留最近 `keep_recent` 条原文（默认 4）。之前会把 raw 清空，
让"原文只留最近 N 条"这句说明名不副实，近端召回只剩摘要。

### 6. 落盘要么是新状态，要么是旧状态

`tmp → flush → fsync → 保留 .prev → os.replace`。
直接覆盖的话，写到一半断电，新旧两个都没了。

---

## 状态码

| 状态 | 含义 | 写记忆 | 计 delivered |
|---|---|---|---|
| `replied` | 真的送出去了 | ✅ | ✅ |
| `skipped` | 逐字重复 / 夜间无新消息 / 无话可说 | ❌ | ❌ |
| `deferred` | 被去重挡下，进待办等补处理 | 补处理时才写 | ❌ |
| `failed` | 模型报错 / 发送失败 | ✅（用户这句） | ❌ |

把 `deferred` 和 `skipped` 分开，是这套系统能诚实统计的前提。

---

## 结构

```
runtime/
├── channel.py    渠道接口 + LocalChannel（核心不认识具体渠道）
├── memory.py     三层记忆：档案 / 摘要 / 原文 + 水位推进
├── scheduler.py  夜间门、去重、delivered 语义
├── engine.py     回合执行：收 → 记 → 判 → 调 → 发 → 记账
├── state.py      原子落盘 + 上一版备份
├── model.py      Model 协议 + 确定性 RuleModel（离线可跑）
└── cli.py        demo / init / chat / ask
```

**接国内模型**：`examples/providers.json` 里已经备好 DeepSeek / 通义千问（兼容模式）/
智谱 / Kimi / 火山方舟 / 本地 Ollama；`python examples/connect.py --list` 看列表，
`--dry` 只打印不发送。key 只放环境变量，仓库里没有密钥。

两个刻意的取舍：

- **核心不认识渠道。** 换渠道只实现 `receive / send / mark_read` 三个方法。
  一旦核心代码里出现 `if key.startswith("private:")` 或写死的端口，系统就只能活在一个渠道里。
- **不内置任何模型 SDK。** 换模型是常态，核心不该因为换模型而改动。
  接真实模型写一个 `CallableModel` 适配器即可。

### 接真实模型

```python
from runtime import Runtime, Memory, Scheduler, CallableModel, LocalChannel

def respond(memory, user_text, now_ts):
    prompt = render(memory)          # 档案 + 摘要 + 召回片段，前缀尽量稳定
    return my_llm(prompt, user_text)

rt = Runtime(LocalChannel(), CallableModel(respond))
```

建议把 `memory` 渲染成**稳定前缀**（档案 + 摘要 + 检索片段），让前缀命中缓存。
前缀一变（比如档案大改），当天成本会明显上升。

---

## 这个 demo 能证明什么 / 不能证明什么

**能证明：** 六条不变量在合成数据上成立，且测试盯着它们；改坏了会红。

**不能证明：**
- 真实模型下的回答质量 —— demo 用的是确定性规则模型，故意的。
- 多用户、并发、分布式 —— 单实例、单进程，没有多租户。
- 长期运行下的性能 —— 没有压测，没有容量数据。

**数据全部是合成的。** 这个仓库里没有任何真实对话、真实用户或真实日志——
不是"脱敏过"，是**从来没进去过**。

---

## 设计笔记

[`docs/design-notes.md`](docs/design-notes.md) 按"症状 → 根因 → 修法 → 怎么钉住"
记录了每处代码为什么长这样：水位为什么用序号、压缩为什么要分块、
`deferred` 和 `skipped` 为什么必须分开、`delivered` 为什么单独一个语义。
末尾有一张"不变量 / 违反后果 / 谁守着"的对照表。

---

## 空白原型与边界

这个仓库提供的是**空白原型**，不是某个已经跑很久的实例。

它不含任何人的角色卡、记忆、对话或关系。演示数据由合成器生成，
**不是真实数据脱敏**——区别在于：脱敏永远要担心漏网之鱼，合成从来没有经过真实数据。

`init --guided` 的空卡，是使用者亲手回答三个问题得到的：

```
1/3 你想让这个实例叫什么？
2/3 它该记住你什么？
3/3 哪些事不许提？
```

四条硬约束写在 [ETHICS.md](ETHICS.md) 里——不是免责声明，是写进代码路径的约束：

- 不声称有意识
- 不复制已有实例
- 记忆归使用者本人：可导出（`python -m runtime export`）、可删除（删目录即可）
- 不提供批量生成人格的能力

**空白原型是"给人养"，不是"给人造"。**

---

## 已知局限

```
· 单实例：一个进程一套状态；多开靠外部锁，没有做
· 无自动评测：记忆正确性靠人工穿刺，没有 ground truth
· 无并发调度：队列是进程内的 list，不是持久队列
· 规则模型很笨：它只证明机制，不证明智能
```

---

## License

MIT
