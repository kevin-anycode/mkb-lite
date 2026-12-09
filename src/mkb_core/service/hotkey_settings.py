"""划词热键配置：config/hotkey.json 持久化（JSON 配置替代迁移表，能轻则轻）。

- 键位串格式 ``修饰键+主键``：修饰键 Ctrl/Alt/Shift/Win 至少一个（不区分
  大小写、乱序输入），主键 A-Z / 0-9 / F1-F24 / Space；
- parse/format 与 Win32 注册参数（修饰键掩码 + 虚拟键码）都是纯函数，
  单测覆盖；坏键串抛 MkbError(HOTKEY_INVALID)，API 层映射 400；
- 默认 Ctrl+Alt+K（决策点 ⑳ 推荐值）、未开窗自动开窗默认开（决策点 ㉑）。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError

DEFAULT_ACCELERATOR = "Ctrl+Alt+K"

MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Win")
_MODIFIER_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "alt": "Alt",
    "shift": "Shift",
    "win": "Win",
    "windows": "Win",
    "super": "Win",
    "meta": "Win",
}

# Win32 RegisterHotKey 修饰键掩码（MOD_ALT/CONTROL/SHIFT/WIN）与 MOD_NOREPEAT。
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MODIFIER_MASKS = {
    "Ctrl": MOD_CONTROL,
    "Alt": MOD_ALT,
    "Shift": MOD_SHIFT,
    "Win": MOD_WIN,
}

_VK_SPACE = 0x20
_VK_F1 = 0x70  # VK_F1..VK_F24 连续

_VALID_MAIN_KEY_ERROR = (
    "快捷键格式无效：主键只支持 A-Z、0-9、F1-F24 或 Space，"
    "且必须至少包含 Ctrl/Alt/Shift/Win 中的一个修饰键。"
)


class HotkeySettings(BaseModel):
    model_config = ConfigDict(frozen=True)
    enabled: bool = True
    launch_window: bool = True
    accelerator: str = DEFAULT_ACCELERATOR
    quick_enabled: bool = True
    quick_accelerator: str = "Alt+Q"


class ParsedHotkey(BaseModel):
    """解析后的键位：修饰键集合 + 主键，纯数据便于断言。"""

    model_config = ConfigDict(frozen=True)
    modifiers: tuple[str, ...]  # 规范顺序（Ctrl, Alt, Shift, Win）
    main_key: str

    @property
    def accelerator(self) -> str:
        return format_accelerator_parts(self.modifiers, self.main_key)

    def modifier_mask(self) -> int:
        mask = 0
        for modifier in self.modifiers:
            mask |= _MODIFIER_MASKS[modifier]
        return mask | MOD_NOREPEAT

    def virtual_key(self) -> int:
        key = self.main_key
        if key == "Space":
            return _VK_SPACE
        if len(key) == 1:
            if key == " ":
                return _VK_SPACE
            if key.isdigit():
                return ord(key)
            return ord(key.upper())
        if key.startswith("F") and key[1:].isdigit():
            return _VK_F1 + int(key[1:]) - 1
        raise MkbError(ErrorCode.HOTKEY_INVALID, _VALID_MAIN_KEY_ERROR)


def format_accelerator_parts(modifiers: tuple[str, ...], main_key: str) -> str:
    parts = [*modifiers, main_key if main_key != " " else "Space"]
    return "+".join(parts)


def parse_accelerator(value: str) -> ParsedHotkey:
    """解析键位串；任何不合法输入抛 MkbError(HOTKEY_INVALID)。"""
    tokens = [token.strip() for token in (value or "").split("+")]
    if len(tokens) < 2 or any(not token for token in tokens):
        raise MkbError(ErrorCode.HOTKEY_INVALID, _VALID_MAIN_KEY_ERROR)

    modifiers: list[str] = []
    main_tokens: list[str] = []
    for token in tokens:
        alias = _MODIFIER_ALIASES.get(token.casefold())
        if alias is not None and not main_tokens:
            if alias in modifiers:
                raise MkbError(
                    ErrorCode.HOTKEY_INVALID, f"快捷键格式无效：{alias} 重复。"
                )
            modifiers.append(alias)
        else:
            main_tokens.append(token)
    if not modifiers or len(main_tokens) != 1:
        raise MkbError(ErrorCode.HOTKEY_INVALID, _VALID_MAIN_KEY_ERROR)

    main_key = main_tokens[0]
    if main_key.casefold() == "space":
        main_key = "Space"
    elif len(main_key) == 1 and main_key.isascii() and main_key.isalnum():
        main_key = main_key.upper()
    elif len(main_key) >= 2 and main_key[0] in "Ff" and main_key[1:].isdigit():
        number = int(main_key[1:])
        if not 1 <= number <= 24:
            raise MkbError(ErrorCode.HOTKEY_INVALID, _VALID_MAIN_KEY_ERROR)
        main_key = f"F{number}"
    else:
        raise MkbError(ErrorCode.HOTKEY_INVALID, _VALID_MAIN_KEY_ERROR)

    ordered = tuple(m for m in MODIFIER_ORDER if m in modifiers)
    return ParsedHotkey(modifiers=ordered, main_key=main_key)


class HotkeySettingsService:
    """hotkey.json 读写（MailSyncSettingsService 同款：锁内读改写全量落盘）。"""

    def __init__(self, config_path: Path) -> None:
        self._config_path = config_path
        self._lock = threading.Lock()
        self._config = self._load()

    def _load(self) -> HotkeySettings:
        try:
            payload = json.loads(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return HotkeySettings()
        try:
            config = HotkeySettings.model_validate(payload)
            parse_accelerator(config.accelerator)  # 落盘内容损坏时回默认
            return config
        except Exception:
            return HotkeySettings()

    def get(self) -> HotkeySettings:
        with self._lock:
            return self._config

    def update(
        self,
        *,
        enabled: bool | None = None,
        launch_window: bool | None = None,
        accelerator: str | None = None,
        quick_enabled: bool | None = None,
        quick_accelerator: str | None = None,
    ) -> HotkeySettings:
        with self._lock:
            current = self._config.model_dump()
            if accelerator is not None:
                # 非法组合在写盘前先拒绝（HOTKEY_INVALID）。
                current["accelerator"] = parse_accelerator(accelerator).accelerator
            if enabled is not None:
                current["enabled"] = enabled
            if launch_window is not None:
                current["launch_window"] = launch_window
            if quick_accelerator is not None:
                current["quick_accelerator"] = parse_accelerator(
                    quick_accelerator
                ).accelerator
            if quick_enabled is not None:
                current["quick_enabled"] = quick_enabled
            self._config = HotkeySettings.model_validate(current)
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            self._config_path.write_text(
                json.dumps(self._config.model_dump(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return self._config
