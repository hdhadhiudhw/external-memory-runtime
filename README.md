# external-memory-runtime

[![tests](https://github.com/hdhadhiudhw/external-memory-runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/hdhadhiudhw/external-memory-runtime/actions/workflows/ci.yml)

A small, runnable runtime for **long-running agents**: event-driven waking + layered memory + observability.

Treat the model as a stateless function. This repository puts **who it is / what it remembers / when it should speak** outside the model, and asks one question:

> Same model, same parameters — if only the external memory and scheduling change,
> can the behaviour stay consistent across days?

It is **not** a framework and **not** an agent product — it is the smallest testable version of three failure modes: memory that gets lost, waking that gets noisy, and "I did it" that is not true.

Pure standard library, no third-party dependencies. **Clone it and run it — no network, no API key, no database.**

```bash
git clone <repo> && cd external-memory-runtime
python -m runtime demo          # six self-checks, synthetic data only
python -m pytest                # full suite
python -m runtime init my-agent -g   # three questions, one blank instance
```

```
============================================================
  Offline self-check: external memory runtime
  Synthetic data; no network, API key or database needed
============================================================

  ✅ memory + cross-day recall    2 compactions | rephrased: I remember this — forgot my umbrella this morning
  ✅ duplicate suppression        3 messages -> ['replied', 'skipped', 'skipped']
  ✅ failure is not success       model error -> failed, delivered=0
  ✅ undelivered is not said      send failed -> failed, delivered=0
  ✅ dedupe survives restart      reopened delivered=1 (was 1), same message does not wake again
  ✅ blocked events are retried   deferred -> retried -> ['replied']

  6/6 passed
```

![architecture](docs/architecture.png)

中文版：[README.zh-CN.md](README.zh-CN.md)

---

## Verify in 30 seconds: invariant -> where -> how to reproduce

| Invariant | Code | How to check (run from the repo root) |
|---|---|---|
| 1. watermark is a sequence, not a timestamp | `runtime/memory.py` `compact()` | `python -m pytest tests/test_memory.py -k "late_arriving or watermark"` |
| 2. write the summary first, then advance the watermark | `runtime/memory.py` `compact()` | `python -m pytest tests/test_memory.py -k "compaction_is_chunked or raw_only_keeps_unprocessed"` |
| 3. advance only to the last message that made it in | `runtime/memory.py` `compact()` | `python -m pytest tests/test_memory.py -k "late_arriving"` |
| 4. blocked is not absent (`deferred` vs `skipped`) | `runtime/engine.py` `turn()` | `python -m pytest tests/test_engine.py -k "deferred or skipped"` |
| 5. not delivered is not said (`delivered`) | `runtime/scheduler.py` | `python -m pytest tests/test_scheduler.py -k "delivery or delivered"` + `python -m runtime demo` (case 3) |
| 6. a write leaves new state or old state | `runtime/state.py` | `python -m pytest tests/test_state.py -k "previous or corrupt"` |

All six are also exercised end-to-end by `python -m runtime demo` (`6/6 passed`).

## The problem this repository solves

Most agents you meet are "you ask, it answers; close the window and it remembers nothing."
Turning that into something **with a yesterday** is not mainly about smarter single turns.
The hard parts are three:

1. **Memory gets lost.** Contexts fill up. Compaction is lossy by nature — if you delete first and summarise later, nothing really happened.
2. **It talks too much.** Without scheduling it only has two states: always awake (expensive) or always asleep (useless).
3. **"I did it" is not the same as having done it.** A model error, or a channel that cannot deliver, recorded as success makes all reported activity fake — and that kind of bug never crashes the program, it only makes the data lie.

This repository is a minimal, runnable, testable implementation of those three problems.

---

## Three layers, one contract

```
memory     what it remembers      — stable, auditable, persona-independent
scheduler    when it may speak     — quiet hours, dedupe, delivered semantics
psyche       what state it is in   — mood / drives / relation, and what they forbid
```

`psyche` is a pure function set: `step(state, events, now, params)` gives byte-identical
output for identical input, `triggers(state)` turns state into **behaviour constraints**
(not dashboard numbers), `render()` emits the four fixed prompt sections, and `unmapped()`
lists what deliberately has no place in the mechanism.

Every threshold is a **default the persona can override**; values that can only be
explained by one specific character are deleted, not migrated. See
[`docs/psyche-rules.md`](docs/psyche-rules.md).

## Six invariants (the core lives here, not in the prompt)

### 1. The watermark is a sequence number, not a timestamp

```python
# memory.py
pending = [m for m in self.raw if m["seq"] > self.watermark_seq]
```

Several messages can share one second, and messages can arrive **late** (external time earlier than what was already processed).
Using `ts` as progress permanently excludes such a message from summaries, and then it is cleared from `raw` — **actually lost**.
`seq` is insertion order: monotonic by construction.

### 2. Write the summary first, then advance the watermark

Reverse the order and compaction becomes a no-op. In `compact()` the two steps sit next to each other with nothing that can throw in between.

### 3. Advance only to "the last message that actually went into this summary"

Not to "now". Otherwise records that did not make it into the summary get cleared.

### 4. Blocked is not the same as absent

```python
# engine.py
if not is_dup:
    self.pending.append(...)      # deferred: retry after the window
    return TurnResult("deferred")
return TurnResult("skipped")      # literal duplicate: really dropped
```

When dedupe blocks **different** content it must go to the pending queue. Otherwise dedupe silently turns into message loss.

### 5. `delivered` semantics: not delivered ≠ said

```python
# scheduler.py
if not ok:
    self.skipped.append((ts, key, "投递失败"))
    return {"delivered": False, "reason": "投递失败"}
self.last_wake_ts[key] = ts       # advance only on real delivery
```

Model errors and channel send failures never advance `last_wake_ts`, never increase the counter, and never block the next retry.

### 2b. A summary is a record, not a string

```python
# memory.py
{"text": "…", "covered_seq": [12, 13, 14], "model": "default_summarizer", "day": 3}
```

`covered_seq` is the anchor: it says *which records this sentence covers*.
Without it you cannot audit ("where did this claim come from"), cannot recompute
(swap in a better summariser), and cannot even detect drift. A bare string is
indistinguishable from a paragraph that quietly diverges from the facts.

Compaction also keeps the last `keep_recent` messages verbatim (default 4).
Earlier versions emptied `raw` completely, which made the docstring ("raw keeps the
last N") false and left near-term recall with nothing but the summary.

### 6. A write leaves either the new state or the old one

`tmp -> flush -> fsync -> keep .prev -> os.replace`.
A plain overwrite loses both copies if power dies mid-write.

---

## Status codes

| Status | Meaning | Writes memory | Counts as delivered |
|---|---|---|---|
| `replied` | really sent | ✅ | ✅ |
| `skipped` | literal duplicate / nothing new at night / nothing to say | ❌ | ❌ |
| `deferred` | blocked by dedupe, queued for retry | when retried | ❌ |
| `failed` | model error / send failure | ✅ (the user's line) | ❌ |

Keeping `deferred` and `skipped` apart is what makes honest statistics possible.

---

## Layout

```
runtime/
├── channel.py    channel protocol + LocalChannel (core knows no concrete channel)
├── memory.py     three layers: profile / summaries / raw + watermark
├── scheduler.py  quiet hours, dedupe, delivered semantics
├── engine.py     one turn: receive -> record -> decide -> call -> send -> account
├── state.py      atomic write + previous version
├── model.py      Model protocol + deterministic RuleModel (runs offline)
└── cli.py        demo / init / chat / ask
```

Two deliberate trade-offs:

- **The core knows no channel.** A different channel implements `receive / send / mark_read`.
  The moment `if key.startswith("private:")` or a hard-coded port appears in the core, the system can only live in one channel.
- **No model SDK is bundled.** Swapping models is normal; the core should not change for it.
  Wrap a real model in a `CallableModel` adapter.

### Plugging in a real model

```python
from runtime import Runtime, Memory, Scheduler, CallableModel, LocalChannel

def respond(memory, user_text, now_ts):
    prompt = render(memory)          # profile + summaries + recall, stable prefix
    return my_llm(prompt, user_text)

rt = Runtime(LocalChannel(), CallableModel(respond))
```

Render `memory` as a **stable prefix** (profile + summaries + recalled fragments) so it hits the provider's prompt cache.
When the prefix changes (say the profile is rewritten), that day's cost jumps.

Runnable examples: [`examples/`](examples/) — offline, config-driven and optional network.

### Using a Chinese model provider

`examples/providers.json` ships ready entries for **DeepSeek, Qwen (DashScope compatible mode),
Zhipu GLM, Moonshot Kimi, Volcengine Ark and local Ollama**. They all speak the same
`/chat/completions` shape, so one adapter covers them:

```bash
python examples/connect.py --list                 # 看有哪些
python examples/connect.py --dry                  # 只打印要发什么，不联网、不花钱
set DEEPSEEK_API_KEY=sk-...                       # key 只放环境变量，仓库里没有密钥
python examples/connect.py --provider deepseek
```

Base URLs follow each vendor's official docs; if one changes, edit `providers.json`
(that is what the file is for). Keys are never stored in the repository.


---

## What this demo proves / does not prove

**Proves:** the six invariants hold on synthetic data, python -m pytest                # full suite — break one and the suite goes red.

**Does not prove:**
- answer quality with a real model — the demo uses a deterministic rule model, on purpose;
- multi-user, concurrency, distribution — single instance, single process, no multi-tenancy;
- long-run performance — no load test, no capacity numbers.

**All data is synthetic.** There is no real conversation, real user or real log in this repository —
not "anonymised", but **never there in the first place**.

---

## Design notes

[`docs/design-notes.md`](docs/design-notes.md) records, for every piece of code, *symptom -> root cause -> fix -> how it is pinned*:
why the watermark is a sequence, why compaction is chunked, why `deferred` and `skipped` must differ,
why `delivered` is its own concept. It ends with a table of *invariant / consequence of violating it / who guards it*.

---

## Blank prototype and boundaries

This repository ships a **blank prototype**, not a trimmed copy of a long-running instance.

It contains no one's character card, memory, conversation or relationships. Demo data is generated by a synthesiser —
the difference from anonymised data is that anonymising always leaves a chance of a leak, while synthetic data never touched the real thing.

The blank card from `init --guided` is produced by the user answering three questions:

```
1/3 What should this instance be called?
2/3 What should it remember about you?
3/3 What must it never bring up?
```

Four hard constraints live in [ETHICS.md](ETHICS.md) — not a disclaimer, but constraints wired into code paths:

- it does not claim to be conscious;
- it does not copy an existing instance;
- memory belongs to the user: exportable (`python -m runtime export`) and deletable (remove the directory);
- no bulk generation of personas.

**A blank prototype is for someone to raise, not for someone to mass-produce.**

---

## Known limits

```
· single instance: one process, one state; multi-open needs an external lock (not done)
· no automated evaluation: memory correctness is checked by hand, no ground truth
· no concurrent scheduling: the queue is an in-process list, not a durable queue
· the rule model is dumb: it proves the mechanism, not intelligence
· duplicate detection is still textual (`same text as last turn`) and only the last
  text is persisted; a redelivered event that is not the immediately previous message
  is not detected. An idempotency key (`event_id`) is the right fix and is not done
```

---

## License

MIT
