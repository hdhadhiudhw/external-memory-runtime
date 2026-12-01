"""自检脚本本身也要被测试：它绿着，才说明那六条不变量还成立。"""
import pytest

from runtime.cli import main
from runtime.demo import CHECKS, run_all


@pytest.mark.parametrize("name,fn", CHECKS)
def test_check_passes(name, fn):
    ok, detail = fn(False)
    assert ok, "%s 失败：%s" % (name, detail)


def test_all_checks_pass():
    results = run_all()
    assert len(results) == len(CHECKS)
    assert all(ok for _, ok, _ in results)


def test_cli_demo_exit_code_is_zero(capsys):
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "6/6" in out
