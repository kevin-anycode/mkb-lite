"""开窗脚本定位：自定义安装目录必须优先于 %LOCALAPPDATA% 里的旧副本。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mkb_core.runtime import window_open as tray_win32


def test_prefers_script_next_to_running_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "custom install"
    exe_dir.mkdir()
    local_script = exe_dir / "mkb-open-window.ps1"
    local_script.write_text("# current version", encoding="utf-8")

    stale_dir = tmp_path / "local" / "MKB"
    stale_dir.mkdir(parents=True)
    (stale_dir / "mkb-open-window.ps1").write_text("# stale", encoding="utf-8")

    monkeypatch.setattr(sys, "executable", str(exe_dir / "mkb-service.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    assert tray_win32.locate_open_window_script() == local_script


def test_falls_back_to_localappdata_when_exe_dir_has_no_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exe_dir = tmp_path / "portable"
    exe_dir.mkdir()
    stale_dir = tmp_path / "local" / "MKB"
    stale_dir.mkdir(parents=True)
    installed = stale_dir / "mkb-open-window.ps1"
    installed.write_text("# installed", encoding="utf-8")

    monkeypatch.setattr(sys, "executable", str(exe_dir / "mkb-service.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))

    assert tray_win32.locate_open_window_script() == installed
