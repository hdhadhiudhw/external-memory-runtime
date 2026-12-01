# Examples

Two examples, one rule: **the runtime core stays free of model SDKs.**

| File | Needs network? | What it shows |
|---|---|---|
| `callable_model.py` | no | wrap any `text in -> text out` function as a model; memory survives a restart; a failed send is recorded as `failed` |
| `connect.py` | optional | config-driven provider adapter: DeepSeek / Qwen / Zhipu / Kimi / Ark / Ollama. `--dry` prints the request without sending |
| `providers.json` | no | the provider table: base_url, model, which env var holds the key |
| `with_openai.py` | yes (optional) | talk to any OpenAI-compatible endpoint with the standard library only; how to render a **stable prefix** for prompt caching |

## Pick a provider (recommended for first contact)

```bash
python examples/connect.py --list          # what is available
python examples/connect.py --dry           # print endpoint/model/prompt, send nothing
set DEEPSEEK_API_KEY=sk-...                # key stays in the environment, never in the repo
python examples/connect.py --provider deepseek
```

## Run the offline one

```bash
python examples/callable_model.py
```

Expected output (short version):

```
[event] 收到：早上出门忘带伞了
[回复] (new) 早上出门忘带伞了
...
second run : TurnResult(status='replied', reply='(remembers) 早上出门忘带伞了 / 忘带伞了怎么办', ...)
send fails : TurnResult(status='failed', ..., reason='发送失败') (delivered must be False)
```

The third case is the important one: when the channel cannot deliver, the turn is
`failed` and `delivered=False` — the scheduler does not advance, so a retry is not
blocked and the stats do not claim a message that never arrived.

## Run the network one (optional)

```bash
set OPENAI_BASE_URL=https://api.deepseek.com/v1
set OPENAI_API_KEY=sk-...
set OPENAI_MODEL=deepseek-chat
python examples/with_openai.py
```

Without `OPENAI_API_KEY` it prints the rendered prompt and returns a placeholder,
so you can see exactly what the model would receive — no key, no request.

## Writing your own adapter

```python
from runtime import Runtime, LocalChannel, CallableModel

def respond(memory, user_text, now_ts):
    prompt = render(memory)          # profile + summaries + recall, stable prefix
    return my_llm(prompt, user_text)

rt = Runtime(LocalChannel(), CallableModel(respond))
```

`CallableModel` takes the same `memory` object the core uses, so retrieval,
watermark and compaction behave exactly as they do in the demo.
