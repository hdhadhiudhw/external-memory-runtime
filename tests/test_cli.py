"""命令行是入口，也得有测试 —— 上面那个 AttributeError 就是这么漏出去的。"""
import json
import os

from runtime.cli import main


def test_ask_returns_answer(capsys):
    assert main(["ask", "我昨天是不是说要给老同学打电话？"]) == 0
    out = capsys.readouterr().out
    assert "老同学" in out


def test_ask_prints_question_and_answer(capsys):
    main(["ask", "出门忘带什么了？"])
    out = capsys.readouterr().out
    assert "你 >" in out and "它 >" in out


def test_init_creates_state(tmp_path):
    d = str(tmp_path / "inst")
    assert main(["init", d]) == 0
    assert os.path.exists(os.path.join(d, "state.json"))


def test_init_refuses_to_overwrite(tmp_path, capsys):
    from runtime.state import atomic_write_json
    d = str(tmp_path / "inst")
    os.makedirs(d)
    atomic_write_json(os.path.join(d, "state.json"), {"memory": {}})
    assert main(["init", d]) == 1
    assert "不覆盖" in capsys.readouterr().out


def test_no_subcommand_prints_help(capsys):
    assert main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def _answers(seq):
    it = iter(seq)
    return lambda *a, **k: next(it)


def test_init_guided_writes_blank_card(tmp_path, monkeypatch):
    """空白原型：卡里只有使用者自己填的三项，没有任何预置人格。"""
    monkeypatch.setattr("builtins.input",
                        _answers(["小七", "我养猫", "工作,前任"]))
    d = str(tmp_path / "inst")
    assert main(["init", d, "-g"]) == 0

    data = json.loads(open(os.path.join(d, "state.json"),
                           encoding="utf-8").read())
    prof = data["memory"]["profile"]
    assert prof["name"] == "小七"
    assert prof["remember"] == "我养猫"
    assert prof["boundaries"] == ["工作", "前任"]


def test_init_guided_with_all_blank_answers(tmp_path, monkeypatch):
    monkeypatch.setattr("builtins.input", _answers(["", "", ""]))
    d = str(tmp_path / "inst")
    assert main(["init", d, "-g"]) == 0

    data = json.loads(open(os.path.join(d, "state.json"),
                           encoding="utf-8").read())
    assert data["memory"]["profile"] == {}


def test_export_prints_memory(tmp_path, capsys):
    """ETHICS 第三条：记忆可导出。"""
    d = str(tmp_path / "inst")
    main(["init", d])
    assert main(["export", "--state", os.path.join(d, "state.json")]) == 0
    assert "profile" in capsys.readouterr().out


def test_export_requires_existing_state(capsys):
    assert main(["export", "--state", "no-such-file.json"]) == 2
