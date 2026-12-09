"""reveal-path 打开文件夹：explorer 命令行构建与窗口置前助手。"""

import sys
from pathlib import Path

from mkb_core.api.app import (
    _bring_new_explorer_window_to_front,
    _explorer_command_line,
    _visible_explorer_windows,
)


def test_dir_command_line_open_directly(tmp_path: Path) -> None:
    assert _explorer_command_line(tmp_path) == f'explorer "{tmp_path}"'


def test_file_command_line_select_in_parent(tmp_path: Path) -> None:
    f = tmp_path / "你好.txt"
    assert _explorer_command_line(f) == f'explorer /select,"{f}"'


def test_visible_explorer_windows_returns_set() -> None:
    result = _visible_explorer_windows()
    if sys.platform != "win32":
        assert result == set()
    else:
        assert isinstance(result, set)


def test_front_bringer_is_noop_without_win32() -> None:
    # 非 Windows 直接返回；Windows 上 guard 也在建线程之前返回，测试零开销。
    assert _bring_new_explorer_window_to_front(set()) is None
