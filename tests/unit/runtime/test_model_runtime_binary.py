"""_runtime_executable：按平台取 llama-server，嵌套目录递归兜底。"""

import sys
from pathlib import Path

from mkb_core.runtime.model_controller import _runtime_executable


def test_runtime_executable_prefers_platform_binary(
    tmp_path: Path, monkeypatch
) -> None:
    (tmp_path / "llama-server").write_bytes(b"m")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert _runtime_executable(tmp_path) == tmp_path / "llama-server"

    monkeypatch.setattr(sys, "platform", "win32")
    assert _runtime_executable(tmp_path) == tmp_path / "llama-server.exe"


def test_runtime_executable_globs_nested_binary(tmp_path: Path, monkeypatch) -> None:
    """mac 官方 tar.gz 解包常带顶层目录，root 下没有就整包递归找。"""
    nested = tmp_path / "llama-b10964-bin-macos-arm64" / "build" / "bin"
    nested.mkdir(parents=True)
    (nested / "llama-server").write_bytes(b"m")

    monkeypatch.setattr(sys, "platform", "darwin")
    assert _runtime_executable(tmp_path) == nested / "llama-server"


def test_runtime_executable_missing_returns_expected_path(tmp_path: Path) -> None:
    """找不到时返回平台默认路径，让上层报「缺运行文件」而不是别的文件。"""
    empty = tmp_path / "empty"
    empty.mkdir()
    assert _runtime_executable(empty) == empty / "llama-server.exe"
