"""状态落盘：原子写 + 上一版备份。

为什么不用 `json.dump(f)` 直接覆盖：
  写到一半断电 / 被杀，旧状态已经没了，新状态是坏的——两个都没了。
  做法：写临时文件 → flush → fsync → 复制上一版为 .prev → os.replace 原子替换。

为什么还要 .prev：
  原子替换只保证"新或旧"，不保证"新是对的"。
  逻辑写坏的时候，新状态是完整但错误的 JSON——这时 .prev 是唯一的退路。
"""
from __future__ import annotations

import json
import os
import shutil


def atomic_write_json(path: str, data: dict) -> None:
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())

    if os.path.exists(path):
        try:
            shutil.copy2(path, path + ".prev")
        except OSError:
            pass

    os.replace(tmp, path)


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_json_or_prev(path: str) -> tuple[dict, str]:
    """读状态；主文件坏了就退回 .prev，并返回实际用了哪个。

    返回 (data, source)，source ∈ {"main", "prev"}。
    两个都坏时抛 FileNotFoundError —— 不静默返回空状态，那等于静默丢记忆。
    """
    for src, p in (("main", path), ("prev", path + ".prev")):
        if not os.path.exists(p):
            continue
        try:
            return load_json(p), src
        except (json.JSONDecodeError, OSError):
            continue
    raise FileNotFoundError("没有可读的状态文件：%s（含 .prev）" % path)
