import json
from pathlib import Path

import httpx
import pytest

from mkb_core.generation.cloud import OpenAICompatibleClient
from mkb_core.generation.routing import RoutingGenerationClient
from mkb_core.service.cloud_model import CloudModelService
from mkb_core.storage.credentials import MemoryCredentialVault


@pytest.fixture
def service(tmp_path: Path) -> CloudModelService:
    return CloudModelService(tmp_path / "config" / "cloud-model.json", MemoryCredentialVault())


class RecordingTransport(httpx.BaseTransport):
    def __init__(self, handler) -> None:
        self.handler = handler
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.handler(request)


def test_config_roundtrip_and_key_never_touches_disk(
    service: CloudModelService,
    tmp_path: Path,
) -> None:
    service.update(
        provider="deepseek",
        base_url="https://api.deepseek.com/v1/",
        model="deepseek-chat",
        enabled=True,
        api_key="sk-secret-1234",
    )

    raw = (tmp_path / "config" / "cloud-model.json").read_text(encoding="utf-8")
    assert "sk-secret-1234" not in raw

    status = service.status()
    assert status.configured is True
    assert status.enabled is True
    assert status.has_key is True
    assert status.key_preview == "***1234"
    assert service.api_key() == "sk-secret-1234"
    assert service.get().base_url == "https://api.deepseek.com/v1"

    # 重新加载（模拟服务重启），配置还在、Key 仍从凭据库取。
    reloaded = CloudModelService(service._config_path, MemoryCredentialVault())
    assert reloaded.get().model == "deepseek-chat"


def test_enable_without_key_is_rejected(service: CloudModelService) -> None:
    with pytest.raises(ValueError):
        service.update(base_url="https://x/v1", model="m", enabled=True, api_key=None)


def test_clear_removes_config_and_key(service: CloudModelService) -> None:
    service.update(base_url="https://x/v1", model="m", api_key="sk-abc")
    service.clear()
    status = service.status()
    assert status.configured is False
    assert status.has_key is False
    assert service.api_key() is None


def test_openai_compatible_client_posts_bearer_and_parses_choices() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer sk-test"
        body = json.loads(request.content)
        assert body["model"] == "deepseek-chat"
        assert body["messages"][0]["role"] == "system"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{\"answer\":\"ok\",\"citations\":[]}"}}]},
        )

    transport = RecordingTransport(handler)
    with httpx.Client(transport=transport) as http_client:
        client = OpenAICompatibleClient(
            "https://api.example.com/v1",
            "deepseek-chat",
            "sk-test",
            http_client=http_client,
        )
        assert "ok" in client.complete("sys", "user", 5.0)
    assert len(transport.requests) == 1


@pytest.mark.parametrize(
    ("status_code", "message_part"),
    [(401, "Key"), (429, "限频"), (500, "HTTP 500")],
)
def test_openai_compatible_client_maps_http_errors(
    status_code: int,
    message_part: str,
) -> None:
    from mkb_core.domain.errors import MkbError

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        client = OpenAICompatibleClient(
            "https://api.example.com/v1",
            "m",
            "sk",
            http_client=http_client,
        )
        with pytest.raises(MkbError) as excinfo:
            client.complete("sys", "user", 5.0)
    assert message_part in str(excinfo.value.args[0])


def test_available_models_uses_saved_key_and_sorts_ids(
    service: CloudModelService,
) -> None:
    service.update(base_url="https://api.example.com/v1/", model="m", api_key="sk-list-1")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        assert request.headers["Authorization"] == "Bearer sk-list-1"
        return httpx.Response(
            200,
            json={"data": [{"id": "glm-4.5"}, {"id": "glm-4-flash"}, {"id": "  "}]},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        models = service.available_models(http_client=http_client)
    assert models == ["glm-4-flash", "glm-4.5"]


def test_available_models_accepts_form_overrides_without_saved_config(
    service: CloudModelService,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://open.bigmodel.cn/api/paas/v4/models"
        assert request.headers["Authorization"] == "Bearer sk-form"
        return httpx.Response(200, json={"data": [{"id": "glm-4-flash"}]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        models = service.available_models(
            base_url="https://open.bigmodel.cn/api/paas/v4",
            api_key="sk-form",
            http_client=http_client,
        )
    assert models == ["glm-4-flash"]


def test_available_models_accepts_bare_list_payload(service: CloudModelService) -> None:
    service.update(base_url="https://x/v1", model="m", api_key="sk-1")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"id": "b-model"}, {"id": "a-model"}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as http_client:
        assert service.available_models(http_client=http_client) == ["a-model", "b-model"]


def test_available_models_requires_url_and_key(service: CloudModelService) -> None:
    with pytest.raises(ValueError):
        service.available_models()

    service.update(base_url="https://x/v1", model="m")
    with pytest.raises(ValueError):
        service.available_models()


@pytest.mark.parametrize(
    ("payload", "status_code", "message_part"),
    [
        ({"data": []}, 200, "没有返回可用模型"),
        ({"data": [{"name": "no-id-field"}]}, 200, "无法解析"),
        ({}, 401, "Key"),
        ({}, 404, "未提供模型列表接口"),
    ],
)
def test_available_models_maps_failures_to_friendly_errors(
    service: CloudModelService,
    payload: dict,
    status_code: int,
    message_part: str,
) -> None:
    from mkb_core.domain.errors import MkbError

    service.update(base_url="https://x/v1", model="m", api_key="sk-1")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as http_client,
        pytest.raises(MkbError) as excinfo,
    ):
        service.available_models(http_client=http_client)
    assert message_part in str(excinfo.value.args[0])


def test_routing_prefers_cloud_and_falls_back_on_failure(
    service: CloudModelService,
) -> None:
    class LocalClient:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, system: str, user: str, timeout_s: float) -> str:
            self.calls += 1
            return "local-answer"

    class FlakyCloud:
        def __init__(self) -> None:
            self.calls = 0

        def complete(self, system: str, user: str, timeout_s: float) -> str:
            self.calls += 1
            raise RuntimeError("network down")

        def close(self) -> None:
            return None

    local = LocalClient()
    routing = RoutingGenerationClient(local, service)
    service.update(base_url="https://x/v1", model="m", api_key="sk-1")

    # 未启用 → 本机
    assert routing.complete("s", "u", 5) == "local-answer"
    assert routing.last_engine == "local"

    # 启用后云端客户端坏掉 → 回落本机且不抛错，并记录云端失败原因
    service.update(enabled=True)
    original_build = service.build_client

    def broken_build(*, timeout_seconds: float = 60.0):
        return FlakyCloud()

    service.build_client = broken_build  # type: ignore[method-assign]
    assert routing.complete("s", "u", 5) == "local-answer"
    assert routing.last_engine == "local"
    assert routing.last_cloud_error == "云端模型服务暂时无法访问。"
    service.build_client = original_build  # type: ignore[method-assign]

    # 恢复正常后走云端，失败原因清空
    class GoodCloud(FlakyCloud):
        def complete(self, system: str, user: str, timeout_s: float) -> str:
            self.calls += 1
            return "cloud-answer"

    service.build_client = lambda *, timeout_seconds: GoodCloud()  # type: ignore[method-assign]
    assert routing.complete("s", "u", 5) == "cloud-answer"
    assert routing.last_engine == "cloud"
    assert routing.last_cloud_error is None
