"""落盘的不变量：原子写、留上一版、坏文件能退回。"""
import json
import os

import pytest

from runtime.state import atomic_write_json, load_json, load_json_or_prev


def test_write_and_read(tmp_path):
    p = str(tmp_path / "s.json")
    atomic_write_json(p, {"a": 1})
    assert load_json(p) == {"a": 1}


def test_second_write_keeps_previous_version(tmp_path):
    p = str(tmp_path / "s.json")
    atomic_write_json(p, {"v": 1})
    atomic_write_json(p, {"v": 2})
    assert load_json(p) == {"v": 2}
    assert load_json(p + ".prev") == {"v": 1}


def test_no_tmp_file_left_behind(tmp_path):
    p = str(tmp_path / "s.json")
    atomic_write_json(p, {"a": 1})
    assert not os.path.exists(p + ".tmp")


def test_corrupt_main_falls_back_to_prev(tmp_path):
    p = str(tmp_path / "s.json")
    atomic_write_json(p, {"v": 1})
    atomic_write_json(p, {"v": 2})
    with open(p, "w", encoding="utf-8") as f:
        f.write("{ 这不是 json")

    data, src = load_json_or_prev(p)
    assert src == "prev"
    assert data == {"v": 1}


def test_missing_everything_raises(tmp_path):
    """两个都坏就报错——静默返回空状态等于静默丢记忆。"""
    with pytest.raises(FileNotFoundError):
        load_json_or_prev(str(tmp_path / "nope.json"))


def test_creates_parent_directory(tmp_path):
    p = str(tmp_path / "nested" / "deep" / "s.json")
    atomic_write_json(p, {"a": 1})
    assert json.loads(open(p, encoding="utf-8").read()) == {"a": 1}
