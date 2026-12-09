"""hotkey.json 配置与键位串解析单测：round-trip、坏键串、规范化、Win32 参数。"""

import json
from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.hotkey_settings import (
    DEFAULT_ACCELERATOR,
    MOD_NOREPEAT,
    HotkeySettingsService,
    parse_accelerator,
)


def test_parse_default_and_normalizes_order_and_case() -> None:
    parsed = parse_accelerator("ctrl+ALT+K")
    assert parsed.modifiers == ("Ctrl", "Alt")
    assert parsed.main_key == "K"
    assert parsed.accelerator == "Ctrl+Alt+K"
    # 乱序输入也能规范成 Ctrl+Alt+Shift+Win 的固定顺序
    assert parse_accelerator("shift+win+ctrl+alt+f1").accelerator == "Ctrl+Alt+Shift+Win+F1"


def test_parse_accepts_all_key_families() -> None:
    assert parse_accelerator("Ctrl+5").main_key == "5"
    assert parse_accelerator("Ctrl+Space").main_key == "Space"
    assert parse_accelerator("Ctrl+F24").main_key == "F24"
    assert parse_accelerator("Ctrl+a").virtual_key() == ord("A")


@pytest.mark.parametrize(
    "bad",
    [
        "",  # 空
        "K",  # 没有修饰键
        "Ctrl",  # 没有主键
        "Ctrl+",  # 主键为空
        "Ctrl+A+B",  # 多个主键
        "Ctrl+Ctrl",  # 修饰键重复
        "Ctrl+F25",  # F 键越界
        "Ctrl+F0",
        "Ctrl+Enter",  # 不支持的主键
        "Ctrl+你",  # 非 ASCII 主键
        "+K",
    ],
)
def test_parse_invalid_raises_hotkey_invalid(bad: str) -> None:
    with pytest.raises(MkbError) as excinfo:
        parse_accelerator(bad)
    assert excinfo.value.code is ErrorCode.HOTKEY_INVALID


def test_modifier_mask_includes_norepeat() -> None:
    parsed = parse_accelerator("Ctrl+Alt+K")
    assert parsed.modifier_mask() & MOD_NOREPEAT
    assert parsed.modifier_mask() & 0x2  # MOD_CONTROL
    assert parsed.modifier_mask() & 0x1  # MOD_ALT


def test_virtual_keys_for_f_and_space() -> None:
    assert parse_accelerator("Ctrl+F1").virtual_key() == 0x70
    assert parse_accelerator("Ctrl+F12").virtual_key() == 0x7B
    assert parse_accelerator("Ctrl+Space").virtual_key() == 0x20
    assert parse_accelerator("Ctrl+9").virtual_key() == ord("9")


def test_service_defaults_and_json_round_trip(tmp_path: Path) -> None:
    service = HotkeySettingsService(tmp_path / "config" / "hotkey.json")
    assert service.get().accelerator == DEFAULT_ACCELERATOR
    assert service.get().enabled is True
    assert service.get().launch_window is True
    assert service.get().quick_enabled is True
    assert service.get().quick_accelerator == "Alt+Q"

    updated = service.update(
        enabled=False, launch_window=False, accelerator="alt+shift+f5",
        quick_enabled=False, quick_accelerator="ctrl+alt+q",
    )
    assert updated.accelerator == "Alt+Shift+F5"
    assert updated.enabled is False
    assert updated.launch_window is False
    assert updated.quick_enabled is False
    assert updated.quick_accelerator == "Ctrl+Alt+Q"

    on_disk = json.loads((tmp_path / "config" / "hotkey.json").read_text(encoding="utf-8"))
    assert on_disk == {
        "enabled": False,
        "launch_window": False,
        "accelerator": "Alt+Shift+F5",
        "quick_enabled": False,
        "quick_accelerator": "Ctrl+Alt+Q",
    }

    # 新实例（服务重启）从盘上恢复
    reloaded = HotkeySettingsService(tmp_path / "config" / "hotkey.json")
    assert reloaded.get() == updated


def test_service_update_rejects_invalid_accelerator_without_writing(tmp_path: Path) -> None:
    config_path = tmp_path / "hotkey.json"
    service = HotkeySettingsService(config_path)
    with pytest.raises(MkbError) as excinfo:
        service.update(accelerator="Ctrl+Enter")
    assert excinfo.value.code is ErrorCode.HOTKEY_INVALID
    assert not config_path.exists()  # 非法组合不落盘
    assert service.get().accelerator == DEFAULT_ACCELERATOR


def test_service_corrupt_file_falls_back_to_defaults(tmp_path: Path) -> None:
    config_path = tmp_path / "hotkey.json"
    config_path.write_text("{not json", encoding="utf-8")
    service = HotkeySettingsService(config_path)
    assert service.get().accelerator == DEFAULT_ACCELERATOR

    config_path.write_text(
        json.dumps({"enabled": True, "launch_window": True, "accelerator": "Ctrl+坏了"}),
        encoding="utf-8",
    )
    assert HotkeySettingsService(config_path).get().accelerator == DEFAULT_ACCELERATOR
