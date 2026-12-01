"""Plug your own model into the runtime — offline, no API key, no third-party packages.

Run from the repository root:

    python examples/callable_model.py

What it shows:
  * how to wrap any "text in -> text out" function as a Model
  * how memory survives a restart (state file)
  * how a failed send is recorded as failed, not as "said it"
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from runtime import CallableModel, LocalChannel, Runtime  # noqa: E402


def my_model(memory, user_text: str, now_ts: int) -> str:
    """A stand-in for a real LLM call.

    Replace the body with your own request, e.g. build a prompt from
    `memory.profile`, `memory.summaries` and `memory.recall(user_text)`,
    then call your model. Nothing else in the runtime needs to change.
    """
    earlier = memory.recall(user_text, exclude=user_text, limit=1)
    if earlier:
        return f"(remembers) {earlier[0][:24]} / {user_text[:24]}"
    return f"(new) {user_text[:24]}"


def main() -> None:
    state = os.path.join(tempfile.mkdtemp(prefix="runtime-example-"), "state.json")

    # 1) first run: say something, then restart
    rt = Runtime(LocalChannel(), CallableModel(my_model), state_path=state, verbose=True)
    rt.turn(ts=1000, key="local:demo", text="早上出门忘带伞了")
    rt.turn(ts=1100, key="local:demo", text="中午吃了碗牛肉面")
    rt.save()
    print("first run  :", rt.stats())

    # 2) second run: same state file, new process-like object
    rt2 = Runtime(LocalChannel(), CallableModel(my_model), state_path=state, verbose=True)
    # ask with words that overlap the stored message, so recall finds it
    result = rt2.turn(ts=2000, key="local:demo", text="忘带伞了怎么办")
    print("second run :", result, rt2.stats())

    # 3) failure is not success: the channel refuses to send
    rt3 = Runtime(LocalChannel(fail_send=True), CallableModel(my_model), verbose=True)
    failed = rt3.turn(ts=3000, key="local:demo", text="这条发不出去")
    print("send fails :", failed, "(delivered must be False)")


if __name__ == "__main__":
    main()
