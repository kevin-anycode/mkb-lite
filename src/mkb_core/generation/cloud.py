"""OpenAI 兼容的云端对话客户端。

阿里百炼、DeepSeek、智谱、MiniMax、豆包等主流服务商都提供
OpenAI 兼容的 chat/completions 接口，统一用一个客户端对接；
差异只体现在 base_url、请求路径和模型名上。
"""

from __future__ import annotations

from typing import Protocol

import httpx

from mkb_core.domain.errors import ErrorCode, MkbError


class KeyProvider(Protocol):
    def load(self, account_id: str) -> str | None: ...


class OpenAICompatibleClient:
    """通过 OpenAI 兼容接口调用云端模型。"""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str,
        *,
        path: str = "/chat/completions",
        timeout_seconds: float = 60.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._path = path if path.startswith("/") else f"/{path}"
        self._timeout_seconds = timeout_seconds
        self._http = http_client or httpx.Client(timeout=timeout_seconds)

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        try:
            response = self._http.post(
                f"{self._base_url}{self._path}",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "temperature": 0,
                    # 推理型模型会先消耗思考 token，且回答要带 64 位 chunk_id 引用，
                    # 512 会在 JSON 中途截断导致拒答。
                    "max_tokens": 2048,
                },
                timeout=timeout_s,
            )
        except httpx.HTTPError as error:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "云端模型服务暂时无法访问。",
            ) from error
        if response.status_code in {401, 403}:
            raise MkbError(ErrorCode.MODEL_UNAVAILABLE, "云端模型 API Key 无效或已过期。")
        if response.status_code == 429:
            raise MkbError(ErrorCode.MODEL_UNAVAILABLE, "云端模型调用超出限频，请稍后再试。")
        if response.status_code >= 400:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                f"云端模型返回错误（HTTP {response.status_code}）。",
            )
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except Exception as error:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "云端模型返回了无法解析的内容。",
            ) from error
        if not isinstance(content, str) or not content.strip():
            raise MkbError(ErrorCode.MODEL_UNAVAILABLE, "云端模型返回了空回答。")
        return content

    def list_models(self, timeout_s: float) -> list[str]:
        """拉取当前 Key 可用的模型 ID（OpenAI 兼容的 GET {base_url}/models）。"""
        try:
            response = self._http.get(
                f"{self._base_url}/models",
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=timeout_s,
            )
        except httpx.HTTPError as error:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "无法访问模型列表接口，请检查接口地址和网络。",
            ) from error
        if response.status_code in {401, 403}:
            raise MkbError(ErrorCode.MODEL_UNAVAILABLE, "云端模型 API Key 无效或已过期。")
        if response.status_code == 429:
            raise MkbError(ErrorCode.MODEL_UNAVAILABLE, "云端模型调用超出限频，请稍后再试。")
        if response.status_code >= 400:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                f"该服务商未提供模型列表接口（HTTP {response.status_code}），请手动填写模型名。",
            )
        try:
            payload = response.json()
            entries = payload["data"] if isinstance(payload, dict) else payload
            names = [entry["id"] if isinstance(entry, dict) else entry for entry in entries]
        except Exception as error:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "模型列表返回了无法解析的内容，请手动填写模型名。",
            ) from error
        cleaned = sorted({name.strip() for name in names if isinstance(name, str) and name.strip()})
        if not cleaned:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "该账号没有返回可用模型，请手动填写模型名。",
            )
        return cleaned

    def close(self) -> None:
        self._http.close()
