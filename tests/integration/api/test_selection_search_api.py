"""划词搜索 API：401/503、poll none/captured/seq 递增、PUT 校验与冲突语义。"""

from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, SelectionSearchApiServices, create_app
from mkb_core.service.hotkey_settings import HotkeySettingsService
from mkb_core.service.selection_search import HotkeyState, SelectionSearchService


class FakeHotkeyLoop:
    """apply_settings 可编程：返回预置 HotkeyState。"""

    def __init__(self, state: HotkeyState) -> None:
        self._state = state
        self.calls = 0

    def apply_settings(self, *, timeout_seconds: float = 3.0) -> HotkeyState:
        self.calls += 1
        return self._state


class _Harness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        with_selection: bool = True,
        loop: FakeHotkeyLoop | None = None,
    ) -> None:
        settings = HotkeySettingsService(tmp_path / "hotkey.json")
        selection = SelectionSearchService() if with_selection else None
        bundle = (
            SelectionSearchApiServices(
                selection=selection,  # type: ignore[arg-type]
                settings=settings,
                hotkey_loop=loop,
            )
            if with_selection
            else None
        )
        self.selection = selection
        self.settings = settings
        services = ApiServices(
            catalog=None,  # type: ignore[arg-type]
            jobs=None,  # type: ignore[arg-type]
            search=None,  # type: ignore[arg-type]
            ask=None,  # type: ignore[arg-type]
            conversations=None,  # type: ignore[arg-type]
            sources=None,  # type: ignore[arg-type]
            selection_search=bundle,
        )
        self.client = TestClient(create_app(services, install_token="local-secret"))
        self.headers = {"Authorization": "Bearer local-secret"}

    def close(self) -> None:
        self.client.close()


def test_selection_search_requires_authorization(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        assert harness.client.get("/v1/selection-search/poll").status_code == 401
        assert harness.client.get("/v1/selection-search/hotkey").status_code == 401
        assert (
            harness.client.put(
                "/v1/selection-search/hotkey", json={"accelerator": "Ctrl+Alt+K"}
            ).status_code
            == 401
        )
    finally:
        harness.close()


def test_poll_unavailable_maps_to_503(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, with_selection=False)
    try:
        response = harness.client.get("/v1/selection-search/poll", headers=harness.headers)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "SELECTION_SEARCH_UNAVAILABLE"
    finally:
        harness.close()


def test_poll_none_then_captured_with_increasing_seq(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        first = harness.client.get(
            "/v1/selection-search/poll", headers=harness.headers
        ).json()["data"]
        assert first["seq_id"] == 0
        assert first["status"] == "none"
        assert first["text"] == ""
        # poll 即心跳：未开过窗时 window_alive 为假
        assert harness.selection.window_alive() is True

        harness.selection.record_text("第一段选中文本")
        second = harness.client.get(
            "/v1/selection-search/poll", headers=harness.headers
        ).json()["data"]
        assert second["seq_id"] == 1
        assert second["status"] == "captured"
        assert second["text"] == "第一段选中文本"

        harness.selection.record_error("NO_CHANGE", "没有取到选中的文字")
        third = harness.client.get(
            "/v1/selection-search/poll", headers=harness.headers
        ).json()["data"]
        assert third["seq_id"] == 2
        assert third["status"] == "error"
        assert third["error_code"] == "NO_CHANGE"
    finally:
        harness.close()


def test_get_hotkey_default_config(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        data = harness.client.get(
            "/v1/selection-search/hotkey", headers=harness.headers
        ).json()["data"]
        assert data == {
            "enabled": True,
            "launch_window": True,
            "accelerator": "Ctrl+Alt+K",
            "registered": False,
            "conflict": False,
            "error": None,
            "quick_enabled": True,
            "quick_accelerator": "Alt+Q",
        }
    finally:
        harness.close()


def test_put_hotkey_without_loop_is_503(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        response = harness.client.put(
            "/v1/selection-search/hotkey",
            headers=harness.headers,
            json={"enabled": True, "launch_window": True, "accelerator": "Ctrl+Alt+K"},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "HOTKEY_LOOP_UNAVAILABLE"
    finally:
        harness.close()


def test_put_hotkey_invalid_accelerator_is_400(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, loop=FakeHotkeyLoop(HotkeyState(registered=True)))
    try:
        response = harness.client.put(
            "/v1/selection-search/hotkey",
            headers=harness.headers,
            json={"enabled": True, "launch_window": True, "accelerator": "Ctrl+Enter"},
        )
        assert response.status_code == 400
        payload = response.json()["error"]
        assert payload["code"] == "HOTKEY_INVALID"
        assert not (tmp_path / "hotkey.json").exists()  # 非法组合不落盘
    finally:
        harness.close()


def test_put_hotkey_applies_and_persists(tmp_path: Path) -> None:
    loop = FakeHotkeyLoop(
        HotkeyState(registered=True, accelerator="Ctrl+Alt+M")
    )
    harness = _Harness(tmp_path, loop=loop)
    try:
        response = harness.client.put(
            "/v1/selection-search/hotkey",
            headers=harness.headers,
            json={"enabled": True, "launch_window": False, "accelerator": "ctrl+alt+m"},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data == {
            "enabled": True,
            "launch_window": False,
            "accelerator": "Ctrl+Alt+M",
            "registered": True,
            "conflict": False,
            "error": None,
            "quick_enabled": True,
            "quick_accelerator": "Alt+Q",
        }
        assert loop.calls == 1  # 改键热更新走了一次命令队列
        # 配置已持久化，新实例可读
        assert HotkeySettingsService(tmp_path / "hotkey.json").get().accelerator == "Ctrl+Alt+M"
    finally:
        harness.close()


def test_put_hotkey_conflict_returns_200_with_conflict_flag(tmp_path: Path) -> None:
    loop = FakeHotkeyLoop(
        HotkeyState(
            registered=False,
            conflict=True,
            error="快捷键 Ctrl+Alt+K 已被其他程序占用，请换一个组合。",
            accelerator="Ctrl+Alt+K",
        )
    )
    harness = _Harness(tmp_path, loop=loop)
    try:
        response = harness.client.put(
            "/v1/selection-search/hotkey",
            headers=harness.headers,
            json={"enabled": True, "launch_window": True, "accelerator": "Ctrl+Alt+K"},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["registered"] is False
        assert data["conflict"] is True
        assert "占用" in data["error"]
    finally:
        harness.close()


def test_conflict_error_is_defined_for_semantic_mapping(tmp_path: Path) -> None:
    """HOTKEY_CONFLICT 错误码存在且可由 MkbError 携带（供未来直接报错路径复用）。"""
    from mkb_core.domain.errors import ErrorCode, MkbError

    error = MkbError(ErrorCode.HOTKEY_CONFLICT, "快捷键冲突。")
    assert error.code is ErrorCode.HOTKEY_CONFLICT
