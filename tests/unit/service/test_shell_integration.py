"""ShellIntegrationService：真实 HKCU 探针键 install 幂等/uninstall 清干净。

测试一律用 ``key_prefix="MKBTest"`` 探针前缀（真实菜单键 MKB.Import 等绝不
触碰），try/finally 保证清理。pytest 不会收集 .ps1 —— 脚本内容守卫在
test_windows_packaging.py，验收脚本 check_shell_menu.ps1 由人工执行。
"""

import contextlib
import winreg
from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.shell_integration import ShellIntegrationService

PROBE_PREFIX = "MKBTest"
PROBE_KEYS = tuple(
    rf"Software\Classes\{target}\shell\MKBTest.MKB.{verb}"
    for target in ("*", "Directory")
    for verb in ("Import", "Search")
)


def _service(tmp_path: Path, **overrides) -> ShellIntegrationService:
    return ShellIntegrationService(
        key_prefix=PROBE_PREFIX,
        script_path=tmp_path / "mkb-shell.ps1",
        exe_path=tmp_path / "mkb-service.exe",
        icon_path=tmp_path / "mkb.ico",
        **overrides,
    )


def _cleanup_probe_keys() -> None:
    for key_path in PROBE_KEYS:
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{key_path}\command")
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)


def _read_default_value(key_path: str) -> str:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        value, _ = winreg.QueryValueEx(key, None)
    return str(value)


def _read_value(key_path: str, name: str) -> str:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        value, _ = winreg.QueryValueEx(key, name)
    return str(value)


def test_install_writes_four_keys_with_labels_icon_and_command(tmp_path: Path) -> None:
    _cleanup_probe_keys()
    (tmp_path / "mkb-shell.ps1").write_text("# probe", encoding="utf-8")
    try:
        status = _service(tmp_path).install()

        assert status.installed is True
        assert status.keys_present == 4
        assert status.keys_total == 4
        assert status.script_found is True
        assert status.labels == ("加入文件库", "用 MKB 搜索内容")
        for key_path in PROBE_KEYS:
            assert _read_value(key_path, "MUIVerb") in {"加入文件库", "用 MKB 搜索内容"}
            # Icon 优先指向品牌 ico（存在时），否则回退 exe
            assert _read_value(key_path, "Icon") in {
                str(tmp_path / "mkb.ico"),
                str(tmp_path / "mkb-service.exe"),
            }
            assert _read_value(key_path, "MultiSelectModel") == "Player"
            command = _read_default_value(rf"{key_path}\command")
            assert str(tmp_path / "mkb-shell.ps1") in command
            expected_action = "import" if key_path.endswith("Import") else "search"
            assert f"-Action {expected_action}" in command
        # 文件键用 %1，目录键用 %V。
        assert "-Path \"%1\"" in _read_default_value(
            rf"{PROBE_KEYS[0]}\command"
        )
        assert "-Path \"%V\"" in _read_default_value(rf"{PROBE_KEYS[2]}\command")
        assert status.command_preview.startswith("powershell.exe")
        assert "%1" in status.command_preview
    finally:
        _cleanup_probe_keys()


def test_install_is_idempotent(tmp_path: Path) -> None:
    _cleanup_probe_keys()
    try:
        service = _service(tmp_path)
        first = service.install()
        second = service.install()
        assert first.installed and second.installed
        assert second.keys_present == 4
        # 重写后命令值仍是预期（覆盖而非残留叠加）。
        assert str(tmp_path / "mkb-shell.ps1") in _read_default_value(
            rf"{PROBE_KEYS[0]}\command"
        )
    finally:
        _cleanup_probe_keys()


def test_uninstall_removes_all_probe_keys_and_is_idempotent(tmp_path: Path) -> None:
    _cleanup_probe_keys()
    try:
        service = _service(tmp_path)
        service.install()
        status = service.uninstall()
        assert status.installed is False
        assert status.keys_present == 0
        for key_path in PROBE_KEYS:
            try:
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
                raise AssertionError(f"probe key still present: {key_path}")
            except FileNotFoundError:
                pass
        # 幂等：再卸一次不抛错。
        assert service.uninstall().keys_present == 0
    finally:
        _cleanup_probe_keys()


def test_status_reports_missing_script_and_partial_keys(tmp_path: Path) -> None:
    _cleanup_probe_keys()
    try:
        missing_script = ShellIntegrationService(
            key_prefix=PROBE_PREFIX,
            script_path=tmp_path / "nope" / "mkb-shell.ps1",
            exe_path=tmp_path / "mkb-service.exe",
        )
        status = missing_script.status()
        assert status.installed is False
        assert status.keys_present == 0
        assert status.script_found is False

        # 只装一半（一个键）→ installed=False，计数正确。
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, PROBE_KEYS[0])
        partial = missing_script.status()
        assert partial.keys_present == 1
        assert partial.installed is False
    finally:
        _cleanup_probe_keys()


def test_write_failure_maps_to_shell_menu_write_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _cleanup_probe_keys()
    try:
        def raise_oserror(*args: object, **kwargs: object) -> None:
            raise OSError("access denied")

        import mkb_core.service.shell_integration as module

        monkeypatch.setattr(module.winreg, "CreateKey", raise_oserror)
        with pytest.raises(MkbError) as error:
            _service(tmp_path).install()
        assert error.value.code is ErrorCode.SHELL_MENU_WRITE_FAILED
    finally:
        monkeypatch.undo()
        _cleanup_probe_keys()
