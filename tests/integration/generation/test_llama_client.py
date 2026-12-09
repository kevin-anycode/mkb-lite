import json

import httpx

from mkb_core.generation.client import LlamaServerClient


def test_llama_client_uses_json_only_local_chat_contract() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": '{"answer":"5%"}'},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LlamaServerClient("http://127.0.0.1:18080", "local-gguf", http=http)

    response = client.complete("system", "user", timeout_s=4.0)

    assert response == '{"answer":"5%"}'
    assert captured["url"] == "http://127.0.0.1:18080/v1/chat/completions"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload == {
        "model": "local-gguf",
        "messages": [
            {"role": "system", "content": "system"},
            {"role": "user", "content": "user"},
        ],
        "temperature": 0,
        "max_tokens": 512,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
