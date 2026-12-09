"""窗口导航信号 API：/v1/window/open 记信号、/v1/window/navigation 轮询读。

回归背景：宠物弹卡点击 → mkb-open-window.ps1，主窗口已存在时脚本只
聚焦旧窗口、丢弃 view，用户点「待办」看到的还是上一个页面。现在
open 前先记信号，主窗口前端 3s 轮询消费后切页。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.service.navigation import NavigationSignalService

_HEADERS = {"Authorization": "Bearer local-secret"}


def _client(navigation: NavigationSignalService | None) -> TestClient:
    services = ApiServices(
        catalog=None,  # type: ignore[arg-type]
        jobs=None,  # type: ignore[arg-type]
        search=None,  # type: ignore[arg-type]
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=None,  # type: ignore[arg-type]
        navigation=navigation,
    )
    return TestClient(create_app(services, install_token="local-secret"))


def test_navigation_requires_authorization() -> None:
    client = _client(NavigationSignalService())
    try:
        assert client.get("/v1/window/navigation").status_code == 401
        assert client.post("/v1/window/open", json={"view": "worklog"}).status_code == 401
    finally:
        client.close()


def test_window_open_emits_navigation_signal(monkeypatch) -> None:
    """open 前记信号；独立窗口专用视图（chat/quick）不发信号。

    open_app_window 内部延迟 import open_window，patch 源模块属性即可拦截
    （否则测试会真的去 subprocess 开浏览器窗口）。
    """
    opened: list[str] = []

    def fake_open_window(view: str) -> None:
        opened.append(view)

    monkeypatch.setattr("mkb_core.runtime.tray_win32.open_window", fake_open_window)

    navigation = NavigationSignalService()
    client = _client(navigation)
    try:
        response = client.post("/v1/window/open", headers=_HEADERS, json={"view": "worklog"})
        assert response.status_code == 200
        assert opened == ["worklog"]

        signal = navigation.poll()
        assert signal.seq_id == 1
        assert signal.view == "worklog"

        # 独立窗口专用视图：照常开窗但不发信号。
        assert client.post(
            "/v1/window/open", headers=_HEADERS, json={"view": "quick"}
        ).status_code == 200
        assert opened == ["worklog", "quick"]
        assert navigation.poll().seq_id == 1

        poll = client.get("/v1/window/navigation", headers=_HEADERS)
        assert poll.status_code == 200
        assert poll.json()["data"]["seq_id"] == 1
        assert poll.json()["data"]["view"] == "worklog"
    finally:
        client.close()
