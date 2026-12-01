"""Optional: talk to a real OpenAI-compatible endpoint (standard library only).

This file is NOT run by the test suite or the demo — it needs network and a key.
Run it only when you want to try a real model:

    set OPENAI_BASE_URL=https://api.deepseek.com/v1     # any OpenAI-compatible base
    set OPENAI_API_KEY=sk-...
    set OPENAI_MODEL=deepseek-chat
    python examples/with_openai.py

Design note: the runtime core has no model SDK dependency. This adapter is the
only place that knows about HTTP, so swapping providers means editing this file,
not the core.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from runtime import CallableModel, LocalChannel, Runtime  # noqa: E402

BASE = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
KEY = os.environ.get("OPENAI_API_KEY", "")
MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def build_prompt(memory, user_text: str) -> str:
    """Render memory as a STABLE prefix, then append the new user turn.

    Stable prefix matters: profile + summaries rarely change, so the provider's
    prompt cache keeps hitting. If you rewrite the prefix every turn, cost jumps.
    """
    parts = []
    if memory.profile:
        parts.append("## Who you are\n" + json.dumps(memory.profile, ensure_ascii=False))
    if memory.summaries:
        parts.append("## What you remember\n" + "；".join(memory.summaries[-20:]))
    recalled = memory.recall(user_text, exclude=user_text, limit=3)
    if recalled:
        parts.append("## Possibly relevant\n" + "\n".join(f"- {x}" for x in recalled))
    return "\n\n".join(parts)


def http_model(memory, user_text: str, now_ts: int) -> str:
    if not KEY:
        # 没 key 不等于"说过"：抛错，让这次 turn 记为 failed。
        raise RuntimeError("no OPENAI_API_KEY set — this example only renders the prompt")
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": build_prompt(memory, user_text)},
            {"role": "user", "content": user_text},
        ],
        "temperature": 0.7,
    }
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + KEY},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
    except urllib.error.HTTPError as e:
        # Never fake success: let the runtime record `failed`.
        raise RuntimeError(f"HTTP {e.code}: {e.read()[:200]!r}") from e
    except Exception as e:  # network, timeout, bad JSON
        raise RuntimeError(str(e)) from e


def main() -> None:
    rt = Runtime(LocalChannel(), CallableModel(http_model), verbose=True)
    rt.turn(ts=1000, key="local:demo", text="早上出门忘带伞了")
    rt.turn(ts=2000, key="local:demo", text="下午会下雨吗")
    print(rt.stats())


if __name__ == "__main__":
    main()
