"""启动打点：安装版必须写，开发/测试默认不写（不污染用户目录）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mkb_core.runtime import boot_trace


def test_trace_writes_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MKB_BOOT_TRACE", "1")
    boot_trace.reset(tmp_path)
    boot_trace.trace("hello", tmp_path)

    text = (tmp_path / "logs" / "startup.log").read_text(encoding="utf-8")
    assert "hello" in text


def test_trace_is_silent_outside_the_installed_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MKB_BOOT_TRACE", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    boot_trace.trace("hello", tmp_path)

    assert not (tmp_path / "logs" / "startup.log").exists()


def test_trace_failure_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MKB_BOOT_TRACE", "1")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(Path, "mkdir", boom)
    boot_trace.trace("hello")  # 不抛异常即通过
