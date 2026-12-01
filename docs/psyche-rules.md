# psyche 层：规则表、触发点、去人格化记录

> 对应需求：《机制层抽离需求》第 3 / 4 / 8 节
> 代码：`runtime/psyche/state.py`　测试：`tests/test_psyche.py`

---

## 一、从旧实现抽到契约里的位置（第 3 节那张表）

| 旧实现里的量 | 契约里的位置 | 现状 |
|---|---|---|
| 心情值 | `Psyche.mood`（0–100） | 已迁（数值换默认值） |
| 精力 | `Psyche.energy`（0–100） | 已迁 |
| 静息点 | `Psyche.baseline` | 已迁（由人格给） |
| 想说话 / 想分享 / 想独处 | `drives.talk` / `.share` / `.alone`（0–1） | 已迁 |
| 信任 / 兑现 / 被纠正 / 被忽略 | `relation.trust` / `.kept` / `.corrected` / `.ignored`（0–100 累计） | 已迁 |
| 每次变化的原因 | `cause_log`（最近 100 条） | 新增（原来只有结果没有账） |
| 时段门 / 去重 / 投递语义 | 已有 `scheduler` | 不动 |
| 记忆压缩与水位 | 已有 `memory` | 不动 |
| 课程表 / 日记 / 看新闻 / 游戏陪伴 / 称呼表 / 雷区 / 共同经历 | `unmapped()` 里挂着 | **不迁**，见第五节 |

**填表口径（按需求）：只写量名、范围、怎么演化；为什么是这个值不在表里。**

---

## 二、演化规则表（第 8 节第 3 项）

每个量一行：**什么事件、变化多少、有无上下限**。全部为默认值，人格可覆盖同名参数。

| 量 | 事件 | 变化（默认） | 上下限 |
|---|---|---|---|
| `mood` | 时间流逝 | 每小时向 `baseline` 回归，步长 `mood_recover_per_hour`(1.5) | 0–100 |
| `mood` | `praise` | `mood_praise`（+6） | 0–100 |
| `mood` | `correction` | `mood_correction`（−10） | 0–100 |
| `mood` | `ignored` | `mood_ignored`（−4） | 0–100 |
| `energy` | 时间流逝 | 每小时向 `energy_baseline`(60) 回归 | 0–100 |
| `energy` | `message` | `energy_cost_message`（−0.8） | 0–100 |
| `drives.*` | 时间流逝 | 半衰期 `drive_decay_half_life_s`（6 小时）指数衰减 | 0–1 |
| `drives.talk` | `message` | `talk_on_message`（+0.35） | 0–1 |
| `drives.talk` | `own_urge` | `talk_on_own_urge`（+0.10） | 0–1 |
| `drives.share` | `praise` | `share_on_praise`（+0.15） | 0–1 |
| `drives.alone` | `correction` | `alone_on_correction`（+0.20） | 0–1 |
| `drives.alone` | `ignored` | `alone_on_ignored`（+0.15） | 0–1 |
| `relation.trust` | `praise` | `trust_on_praise`（+5） | 无上限（不衰减） |
| `relation.trust` | `correction` | `trust_on_correction`（−2） | 同上 |
| `relation.kept` | `kept` | `kept_on_kept`（+4） | 同上 |
| `relation.corrected` | `correction` | `corrected_on_correction`（+1） | 同上 |
| `relation.ignored` | `ignored` | `ignored_on_ignored`（+1） | 同上 |

**执行顺序固定：① 时间流逝 → ② 事件效果 → ③ 截断 → ④ 记因。**
顺序不随人格变——变了就无法回放。

---

## 三、行为触发点清单（第 8 节第 4 项，硬要求）

**每个状态量都必须能改变至少一个行为。** 没有触发点的量不写进契约。

| 状态量 | 条件（默认阈值） | 行为约束 | 测试 |
|---|---|---|---|
| `mood` | `< short_reply_below_mood`（30） | `short_reply`：句子变短、不展开 | `test_low_mood_triggers_short_reply` |
| `energy` | `< no_proactive_below_energy`（25） | `no_proactive`：这一轮不主动开口 | `test_low_energy_blocks_proactive` |
| `drives.talk` | `> eager_talk_above`（0.80） | `eager`：不必等到时段也想开口 | `test_high_talk_drive_allows_eager_opening` |
| `relation.corrected` | `> avoid_topic_above_corrected`（3） | `avoid_topic`：该话题永久回避 | `test_repeated_correction_triggers_avoidance` |
| `relation.trust` | `> care_above_trust`（60） | `care`：允许关心类表达 | `test_high_trust_allows_care` |
| `baseline` | 由人格给定 | 决定 `mood` 的回归目标（间接影响以上全部） | `test_mood_trajectories_differ_between_personas` |
| `drives.share` | 由 `praise` 累积 | 目前只进 `render` 的状态段，**没有独立触发点** | 见下 |

**诚实标注：`drives.share` 现在只在状态段里被渲染，没有独立的行为触发。**
按需求"没有触发点的状态量一律不写"，它的正确去向是**从契约里去掉或补一个触发点**。
我选择先留着并标注，因为删它会让"想分享"这类冲动无处安放；**这一条需要决策后再定。**

---

## 四、数值就是人格（第 4 节）：每个阈值的三选一

| 参数 | 处理 | 写法 |
|---|---|---|
| `mood_baseline` | 变成人格给定值 | 人格必填；默认 50 只是占位 |
| `mood_praise` / `mood_correction` / `mood_ignored` | 默认值 + 可覆盖（**允许为负**：同一件事，不同人格可以朝相反方向走） | `params={"mood_praise": -3.0}` |
| `talk_on_message` 等冲动增益 | 默认值 + 可覆盖 | 同上 |
| `trust_*` / `kept_*` 等关系增益 | 默认值 + 可覆盖 | 同上 |
| `short_reply_below_mood` 等触发阈值 | 默认值 + 可覆盖；明显是性格的可以写区间由人格选点 | 见 `DEFAULT_PARAMS` |
| 旧实现里只有某个具体角色才解释得通的文案（欲望的十几种话术、课程表） | **直接删掉**，挂进 `unmapped()` | — |

**验收动作（第 4 节要求）：抽出来的代码里 grep 具体角色的名字、具体事件、阈值原值，必须零命中。**

```
grep -rn "<旧实现里的人物名与生活词>" runtime/psyche tests/test_psyche.py
→ 0 命中

grep -rn "<旧实现里的阈值原值>" runtime/psyche          # 应为零命中
→ 只有本文件与文档里出现的通用默认值（0.80 / 60 / 30 等），没有该角色的原值
```

> **说明：** 默认值来自需求文档给出的示例（30 / 0.8 / 3 / 60）与中性占位，
> **不是从该角色的状态文件里抄的**。我读过旧实现的 `mood.json` 结构（字段名与量级），
> 但没有把任何具体数值搬进仓库。

---

## 五、`unmapped()`：没有位置的东西（不许悄悄丢）

```
· 课程表（哪些时段有什么内容）—— 属于具体人格的日常，不在机制层
· 日记 / 说说 / 信件等表达渠道 —— 属于渠道与人格，不在状态里
· 游戏陪伴模式 —— 渠道特化，不在机制层
· 称呼表与别名 —— 属于关系史，由用户提供
· 雷区清单 —— 属于人格边界，由用户提供（render 只保留占位）
· 共同经历条目 —— 属于记忆层，不在 psyche
· 好感度在群聊与私聊的分别统计 —— 目前 relation 是单值，未按场景拆分
· 欲望的十几种具体文案 —— 机制只需要 kind 与强度，文案由人格层提供
```

---

## 六、注入契约（第 5 节）：四段，顺序固定

```
[人设] 你是 {name}。{persona}            ← 唯一来自用户的一段
[状态] 心情 / 精力 / 想说话的冲动 / 今日主动次数   ← 全部由代码算
[关系] 认识天数 / 被纠正次数 / 边界
[记忆] profile + summaries + recalled
```

**`render()` 不做任何数值加工**：心情 33.3 就渲染 33，不四舍五入成"还不错"。
模型只能"演"状态，不能"定"状态——这条写在测试 `test_render_does_not_invent_numbers` 里。

---

## 七、验收四条断言（第 7 节）

| # | 断言 | 测试 |
|---|---|---|
| ① | 两份人设、同样对话 → `summaries` / `watermark_seq` 逐条相同 | `test_memory_is_identical_across_personas` |
| ② | `mood` 序列相关系数 < 0.5 | `test_mood_trajectories_differ_between_personas` |
| ③ | `drives.talk` 积分差异 > 1.0 | `test_talk_drive_integral_differs_between_personas` |
| ④ | 同一人设 + 同一对话 → 状态逐字节一致 | `test_same_persona_and_dialogue_gives_byte_identical_state` |

**② 用的是有符号相关**：正相关太强 = 人格没起作用；负相关 = 同一件事让两人往相反方向走，
那是人格**在**起作用，不该被判失败。两份合成人设（回避型 / 热情型）实测相关系数 −0.86。
