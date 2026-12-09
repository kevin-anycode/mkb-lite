"""开应用窗口（视图 → 窗口）。

窗口本身由原生壳（apps/desktop-win，MKB.exe）创建：

- 原生壳模式（MKB_NATIVE_SHELL=1）：POST 壳的回环 IPC（127.0.0.1:7499），
  由 C# WindowOpener 单例开窗；
- 壳不在时退回 ``mkb-open-window.ps1``（Edge app 窗），兼容直接跑
  mkb-service.exe 的开发/脚本场景。

从 tray_win32.py 抽出来：Python 托盘/宠物已删除，但 HTTP 的
``POST /v1/window/open`` 仍要能开窗。
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

_LOGGER = logging.getLogger(__name__)


def locate_open_window_script() -> Path | None:
    """开窗脚本：当前安装目录优先，其次 %LOCALAPPDATA%\\MKB，仓库兜底。

    当前运行的 exe 旁边的脚本才是与本体匹配的版本：用户把新版装到自定义
    目录时，%LOCALAPPDATA%\\MKB 里可能还留着旧脚本，调用它会「点了没反应」。
    """
    candidates: list[Path] = [
        Path(sys.executable).resolve().parent / "mkb-open-window.ps1"
    ]
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        candidates.append(Path(local_app_data) / "MKB" / "mkb-open-window.ps1")
    candidates.append(
        Path(__file__).resolve().parents[3] / "scripts" / "mkb-open-window.ps1"
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def open_window(view: str) -> None:
    """开对应视图的应用窗口。"""
    if os.environ.get("MKB_NATIVE_SHELL", "").strip() == "1":
        try:
            _open_window_via_ipc(view)
            return
        except Exception:
            _LOGGER.warning("IPC 开窗失败，退回 PowerShell 脚本", exc_info=True)
    _open_window_via_script(view)


def _open_window_via_ipc(view: str) -> None:
    """POST http://127.0.0.1:7499/window?view=<view>（30 秒超时=壳等服务就绪）。"""
    import urllib.parse
    import urllib.request

    request = urllib.request.Request(
        "http://127.0.0.1:7499/window?view=" + urllib.parse.quote(view),
        method="POST",
        data=b"",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        response.read()


def _open_window_via_script(view: str) -> None:
    """subprocess 调 mkb-open-window.ps1 开对应视图的应用窗口。"""
    script = locate_open_window_script()
    if script is None:
        raise RuntimeError("未找到 mkb-open-window.ps1")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # 不依赖 PATH：服务可能由计划任务/精简环境拉起，PATH 里未必有 powershell。
    powershell = (
        Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    executable = str(powershell) if powershell.is_file() else "powershell"
    result = subprocess.run(
        [
            executable,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-View",
            view,
        ],
        timeout=45.0,
        capture_output=True,
        creationflags=creationflags,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or b"").decode(
            "utf-8", errors="replace"
        )
        raise RuntimeError(
            f"mkb-open-window.ps1 退出码 {result.returncode}: {detail[:200]}"
            f"（脚本：{script}）"
        )
