import os
import subprocess
import sys


def test_python_module_exposes_service_cli() -> None:
    # 子进程的 stdout 默认跟随系统代码页：英文版 Windows 是 cp1252，
    # typer/rich 输出帮助里的框线字符会直接 UnicodeEncodeError 退出 1。
    # 固定子进程输出为 UTF-8，测试结果才与机器语言环境无关。
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [sys.executable, "-m", "mkb_core", "--help"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )

    assert result.returncode == 0
    assert "serve" in result.stdout
