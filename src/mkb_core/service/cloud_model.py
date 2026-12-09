"""云端模型配置：厂商预设、持久化与 API Key 管理。

非敏感信息（厂商、地址、模型名、开关）存数据目录下的 JSON；
API Key 存 Windows 凭据管理器，绝不落盘到配置文件。
"""

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict

from mkb_core.generation.cloud import OpenAICompatibleClient
from mkb_core.storage.credentials import CredentialVault

_VAULT_ACCOUNT = "cloud-model-api-key"
_KEY_PREVIEW_VISIBLE = 4

PROVIDER_PRESETS: tuple[dict[str, str], ...] = (
    {
        "id": "dashscope",
        "label": "阿里百炼",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
    },
    {
        "id": "minimax",
        "label": "MiniMax",
        "base_url": "https://api.minimaxi.com/v1/text",
        "path": "/chatcompletion_v2",
        "model": "abab6.5s-chat",
    },
    {
        "id": "doubao",
        "label": "豆包（火山方舟）",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "doubao-1.5-pro-32k",
    },
    {
        "id": "custom",
        "label": "自定义",
        "base_url": "",
        "model": "",
    },
)


class CloudModelConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    provider: str = "deepseek"
    base_url: str = ""
    model: str = ""
    path: str = "/chat/completions"
    enabled: bool = False


class CloudModelStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    configured: bool
    provider: str
    base_url: str
    model: str
    enabled: bool
    has_key: bool
    key_preview: str


class CloudModelService:
    def __init__(self, config_path: Path, vault: CredentialVault) -> None:
        self._config_path = config_path
        self._vault = vault
        self._lock = threading.RLock()
        self._config = self._load()

    def _load(self) -> CloudModelConfig:
        try:
            payload = json.loads(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return CloudModelConfig()
        try:
            return CloudModelConfig.model_validate(payload)
        except Exception:
            return CloudModelConfig()

    def get(self) -> CloudModelConfig:
        with self._lock:
            return self._config

    def update(
        self,
        *,
        provider: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        path: str | None = None,
        enabled: bool | None = None,
        api_key: str | None = None,
    ) -> CloudModelConfig:
        with self._lock:
            updates: dict[str, object] = {}
            if provider is not None:
                updates["provider"] = provider.strip() or "custom"
            if base_url is not None:
                updates["base_url"] = base_url.strip().rstrip("/")
            if model is not None:
                updates["model"] = model.strip()
            if path is not None and path.strip():
                cleaned = path.strip()
                updates["path"] = cleaned if cleaned.startswith("/") else f"/{cleaned}"
            if enabled is not None:
                updates["enabled"] = enabled
            self._config = self._config.model_copy(update=updates)
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            self._config_path.write_text(
                self._config.model_dump_json(indent=2),
                encoding="utf-8",
            )
            if api_key:
                self._vault.store(_VAULT_ACCOUNT, api_key)
            if self._config.enabled and not self._vault.load(_VAULT_ACCOUNT):
                raise ValueError("api key is required to enable cloud model")
            return self._config

    def clear(self) -> None:
        with self._lock:
            self._config = CloudModelConfig()
            with contextlib.suppress(OSError):
                self._config_path.unlink(missing_ok=True)
            self._vault.delete(_VAULT_ACCOUNT)

    def api_key(self) -> str | None:
        return self._vault.load(_VAULT_ACCOUNT)

    def status(self) -> CloudModelStatus:
        with self._lock:
            key = self._vault.load(_VAULT_ACCOUNT)
            ready = bool(self._config.base_url and self._config.model and key)
            preview = ""
            if key:
                visible = key[-_KEY_PREVIEW_VISIBLE:] if len(key) > _KEY_PREVIEW_VISIBLE else ""
                preview = f"***{visible}"
            return CloudModelStatus(
                configured=ready,
                provider=self._config.provider,
                base_url=self._config.base_url,
                model=self._config.model,
                enabled=self._config.enabled and ready,
                has_key=key is not None,
                key_preview=preview,
            )

    def build_client(self, *, timeout_seconds: float = 60.0) -> OpenAICompatibleClient | None:
        """按当前配置构造云端客户端；未就绪时返回 None。"""
        with self._lock:
            key = self.api_key()
            config = self._config
        if not (config.base_url and config.model and key):
            return None
        return OpenAICompatibleClient(
            config.base_url,
            config.model,
            key,
            path=config.path,
            timeout_seconds=timeout_seconds,
        )

    def available_models(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float = 15.0,
        http_client: httpx.Client | None = None,
    ) -> list[str]:
        """用已保存（或本次传入）的 Key 拉取该服务商可用的模型 ID 列表。

        表单里刚填、尚未保存的地址和 Key 可以直接传入，不必先保存配置。
        """
        with self._lock:
            config = self._config
            key = (api_key or "").strip() or self._vault.load(_VAULT_ACCOUNT)
            url = (base_url or "").strip().rstrip("/") or config.base_url
        if not url or not key:
            raise ValueError("base url and api key are required to list models")
        client = OpenAICompatibleClient(
            url,
            "",
            key,
            timeout_seconds=timeout_seconds,
            http_client=http_client,
        )
        try:
            return client.list_models(timeout_s=timeout_seconds)
        finally:
            client.close()


def provider_presets() -> list[dict[str, str]]:
    return [dict(preset) for preset in PROVIDER_PRESETS]
