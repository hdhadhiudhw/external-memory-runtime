"""Connect the runtime to a real model provider — standard library only.

Usage (from the repo root):

    python examples/connect.py --dry                 # 默认 deepseek，只打印不发送
    python examples/connect.py                       # 真的发一次
    python examples/connect.py --provider qwen
    python examples/connect.py --list                # 看有哪些供应商

API keys are never stored in this repo. Each provider entry names the
environment variable that holds its key, e.g.:

    set DEEPSEEK_API_KEY=sk-...          (PowerShell: $env:DEEPSEEK_API_KEY="sk-...")

Providers live in examples/providers.json — edit that file to add or change one.
All of them speak the OpenAI-compatible /chat/completions shape; that is why this
single adapter covers DeepSeek, Qwen (DashScope compatible mode), Zhipu, Kimi,
Volcengine Ark and local Ollama.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from runtime import CallableModel, LocalChannel, Runtime  # noqa: E402

CONFIG = os.path.join(HERE, "providers.json")


def load_providers(path: str = CONFIG) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_prompt(memory, user_text: str) -> str:
    """Render memory as a STABLE prefix, then append the new user turn.

    Stable prefix matters: profile + summaries rarely change, so the provider's
    prompt cache keeps hitting. Rewrite the prefix every turn and cost jumps.
    """
    parts = []
    if memory.profile:
        parts.append("## 你是谁 / Who you are\n" + json.dumps(memory.profile, ensure_ascii=False))
    if memory.summaries:
        parts.append("## 你记得 / What you remember\n" + "；".join(memory.summaries[-20:]))
    recalled = memory.recall(user_text, exclude=user_text, limit=3)
    if recalled:
        parts.append("## 可能相关 / Possibly relevant\n" + "\n".join(f"- {x}" for x in recalled))
    return "\n\n".join(parts)


def make_model(cfg: dict, dry: bool = False):
    base = cfg["base_url"].rstrip("/")
    model = cfg["model"]
    key_env = cfg.get("api_key_env", "")
    key = os.environ.get(key_env, "") if key_env else ""

    def model_fn(memory, user_text: str, now_ts: int) -> str:
        prompt = build_prompt(memory, user_text)
        if dry:
            print("---- endpoint ----")
            print(base + "/chat/completions")
            print("---- model ----")
            print(model, "| key from:", key_env or "(none)", "| key set:", bool(key))
            print("---- system prompt ----")
            print(prompt or "(empty)")
            print("---- user ----")
            print(user_text)
            return f"(dry-run, not sent) {user_text[:20]}"
        if not key and not cfg.get("no_key_needed"):
            # 没 key 就等于发不出去：抛错，让这一次 turn 记为 failed，
            # 而不是返回一句占位串假装 replied。
            raise RuntimeError(f"no {key_env} set — use --dry to inspect the prompt")
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": user_text},
            ],
            "temperature": 0.7,
        }
        req = urllib.request.Request(
            base + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + key} if key else {})},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            # Never fake success: the runtime records this turn as `failed`.
            raise RuntimeError(f"HTTP {e.code}: {e.read()[:160]!r}") from e
        except Exception as e:
            raise RuntimeError(str(e)) from e

    return CallableModel(model_fn)


def main() -> None:
    conf = load_providers()
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default=conf.get("default", "deepseek"))
    ap.add_argument("--list", action="store_true", help="列出可用供应商")
    ap.add_argument("--dry", action="store_true", help="只打印要发的内容，不联网")
    args = ap.parse_args()

    if args.list:
        for name, cfg in conf["providers"].items():
            print(f"  {name:9s} {cfg['label']}  ({cfg['model']}, key: {cfg['api_key_env']})")
        return

    cfg = conf["providers"].get(args.provider)
    if not cfg:
        sys.exit(f"未知供应商 {args.provider}；用 --list 看可用的")

    rt = Runtime(LocalChannel(), make_model(cfg, dry=args.dry), verbose=True)
    rt.turn(ts=1000, key="local:demo", text="早上出门忘带伞了")
    rt.turn(ts=2000, key="local:demo", text="下午会下雨吗")
    print(rt.stats())


if __name__ == "__main__":
    main()
