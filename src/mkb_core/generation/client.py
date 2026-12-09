from typing import Protocol

import httpx


class GenerationClient(Protocol):
    def complete(self, system: str, user: str, timeout_s: float) -> str: ...


class LlamaServerClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        http: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._http = http or httpx.Client()

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        response = self._http.post(
            f"{self._base_url}/v1/chat/completions",
            json={
                "model": self._model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": 0,
                "max_tokens": 512,
                "response_format": {"type": "json_object"},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=timeout_s,
        )
        response.raise_for_status()
        payload = response.json()
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise ValueError("llama.cpp returned an invalid chat response") from error
        if not isinstance(content, str):
            raise ValueError("llama.cpp returned non-text chat content")
        return content

