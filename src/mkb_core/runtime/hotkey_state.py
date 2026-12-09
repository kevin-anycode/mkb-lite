"""全局热键状态（Python 侧只留占位）。

``Ctrl+Alt+K``（划词搜索）与 ``Alt+Q``（快速搜索）现在由原生壳
（apps/desktop-win 的 HotkeyLoop.cs）用 RegisterHotKey 注册，服务进程不再
跑 Win32 热键循环。HTTP 仍然要回答「保存后的注册状态」：

- ``GET  /v1/selection-search/hotkey``：读设置 + selection.hotkey_state()
- ``PUT  /v1/selection-search/hotkey``：写设置 → 这里返回新状态

所以本模块只做「设置已生效」的状态回填，保持响应结构不变。
"""

from __future__ import annotations

import logging

from mkb_core.service.hotkey_settings import HotkeySettingsService
from mkb_core.service.selection_search import HotkeyState, SelectionSearchService

_LOGGER = logging.getLogger(__name__)


class NativeHotkeyState:
    """原生壳负责真正的注册；这里把设置值映射成注册状态。"""

    def __init__(
        self,
        settings: HotkeySettingsService,
        selection: SelectionSearchService,
    ) -> None:
        self._settings = settings
        self._selection = selection

    def apply_settings(self, *, timeout_seconds: float = 3.0) -> HotkeyState:
        del timeout_seconds  # 兼容旧 HotkeyLoop.apply_settings 的签名
        settings = self._settings.get()
        state = HotkeyState(
            registered=bool(settings.enabled),
            conflict=False,
            error=None,
            accelerator=settings.accelerator,
        )
        try:
            self._selection.update_hotkey_state(state)
        except Exception:  # pragma: no cover - 状态回填失败不影响设置保存
            _LOGGER.warning("回填热键状态失败", exc_info=True)
        return state
