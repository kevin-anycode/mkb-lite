import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, ModelApiServices, create_app
from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import SourceDocument
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.models.catalog import ExperienceProfile, ModelCatalog
from mkb_core.models.hardware import HardwareReport
from mkb_core.models.installation import InstallationState
from mkb_core.service.catalog import Catalog
from mkb_core.service.cloud_model import CloudModelService
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.storage import StorageService
from mkb_core.storage.credentials import MemoryCredentialVault


class UnusedAskService:
    pass


class StubHardware:
    def detect(self, models_root: Path) -> HardwareReport:
        del models_root
        return HardwareReport(
            windows_version="Windows 11",
            physical_cores=8,
            logical_cores=16,
            total_memory_bytes=16 * 1024**3,
            available_memory_bytes=8 * 1024**3,
            free_disk_bytes=20 * 1024**3,
            nvidia_gpu_name=None,
            nvidia_vram_bytes=None,
        )


class StubInstallation:
    def __init__(self) -> None:
        self.current = InstallationState(
            status="NOT_INSTALLED",
            profile=None,
            bytes_downloaded=0,
            bytes_total=0,
            component_label=None,
            error_code=None,
            error_message=None,
            ai_available=False,
        )

    def status(self) -> InstallationState:
        return self.current

    def start(self, profile: ExperienceProfile) -> InstallationState:
        self.current = self.current.model_copy(
            update={"status": "DOWNLOADING", "profile": profile, "bytes_total": 100}
        )
        return self.current

    def pause(self) -> InstallationState:
        self.current = self.current.model_copy(update={"status": "PAUSED"})
        return self.current

    def resume(self) -> InstallationState:
        self.current = self.current.model_copy(update={"status": "DOWNLOADING"})
        return self.current

    def retry(self) -> InstallationState:
        return self.start(self.current.profile or ExperienceProfile.FAST)

    def remove(self) -> InstallationState:
        self.__init__()
        return self.current


@pytest.fixture
def api(tmp_path: Path) -> tuple[TestClient, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=UnusedAskService(),
        conversations=ConversationService(database),
        sources=SourceService(catalog, tmp_path / "indexes"),
        cloud_model=CloudModelService(
            tmp_path / "config" / "cloud-model.json", MemoryCredentialVault()
        ),
    )
    client = TestClient(create_app(services, install_token="secret-install-token"))
    yield client, database
    database.close()


def test_health_is_public_and_excludes_install_token(
    api: tuple[TestClient, ApplicationDatabase],
) -> None:
    client, _ = api
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "schema_version": 1,
        "status": "ok",
        "model_status": "unknown",
    }
    assert "secret-install-token" not in response.text


def test_health_reads_live_model_status(api: tuple[TestClient, ApplicationDatabase]) -> None:
    client, _ = api
    current = {"status": "UNAVAILABLE"}
    live = TestClient(
        create_app(
            client.app.state.services,
            install_token="secret-install-token",
            model_status=lambda: current["status"],
        )
    )

    assert live.get("/health").json()["model_status"] == "UNAVAILABLE"
    current["status"] = "READY"
    assert live.get("/health").json()["model_status"] == "READY"


def test_model_management_routes_expose_safe_fixed_operations(
    api: tuple[TestClient, ApplicationDatabase],
    tmp_path: Path,
) -> None:
    client, _ = api
    services = client.app.state.services
    services = ApiServices(
        catalog=services.catalog,
        jobs=services.jobs,
        search=services.search,
        ask=services.ask,
        conversations=services.conversations,
        sources=services.sources,
        models=ModelApiServices(
            hardware=StubHardware(),
            models_root=tmp_path / "models",
            catalog=ModelCatalog.load_builtin(),
            installation=StubInstallation(),
        ),
    )
    managed = TestClient(create_app(services, install_token="secret-install-token"))
    headers = {"Authorization": "Bearer secret-install-token"}

    hardware = managed.get("/v1/hardware", headers=headers)
    catalog = managed.get("/v1/model-catalog", headers=headers)
    started = managed.post(
        "/v1/model-installation/start",
        headers=headers,
        json={"profile": "FAST"},
    )
    paused = managed.post("/v1/model-installation/pause", headers=headers)
    resumed = managed.post("/v1/model-installation/resume", headers=headers)
    removed = managed.delete("/v1/model-installation", headers=headers)

    assert hardware.json()["data"]["recommendation"]["profile"] == "BALANCED"
    assert catalog.json()["data"]["profiles"][0]["download_bytes"] > 0
    assert "mirrors" not in catalog.text
    assert "sha256" not in catalog.text
    assert started.json()["data"]["status"] == "DOWNLOADING"
    assert paused.json()["data"]["status"] == "PAUSED"
    assert resumed.json()["data"]["status"] == "DOWNLOADING"
    # 内置默认模型不允许卸载，卸载端点已移除。
    assert removed.status_code == 405


@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("GET", "/v1/knowledge-bases", None),
        ("POST", "/v1/knowledge-bases", {"name": "工作", "color": "blue"}),
        ("POST", "/v1/imports", {"knowledge_base_id": "kb", "paths": ["C:/a.txt"]}),
        ("GET", "/v1/jobs/missing", None),
        ("POST", "/v1/search", {"query": "合同", "knowledge_base_ids": ["kb"]}),
        ("POST", "/v1/ask", {"question": "合同？", "knowledge_base_ids": ["kb"]}),
        ("GET", "/v1/conversations/missing", None),
        ("GET", "/v1/sources/document/chunk", None),
        ("GET", "/v1/hardware", None),
        ("GET", "/v1/model-catalog", None),
        ("GET", "/v1/model-installation", None),
        ("POST", "/v1/model-installation/start", {"profile": "FAST"}),
        ("POST", "/v1/model-installation/pause", None),
        ("POST", "/v1/model-installation/resume", None),
        ("POST", "/v1/model-installation/retry", None),
        ("GET", "/v1/system/scan-roots", None),
        ("POST", "/v1/system/scan-documents", {"roots": ()}),
        ("POST", "/v1/system/reveal-path", {"path": "C:/tmp"}),
        ("GET", "/v1/documents/missing", None),
        ("DELETE", "/v1/documents/missing", None),
    ],
)
def test_every_v1_route_requires_install_token(
    api: tuple[TestClient, ApplicationDatabase],
    method: str,
    path: str,
    json_body: dict[str, object] | None,
) -> None:
    client, _ = api
    response = client.request(method, path, json=json_body)

    assert response.status_code == 401
    assert response.json() == {
        "error": {
            "code": "UNAUTHORIZED",
            "message": "需要本机应用授权。",
            "retryable": False,
        }
    }


def test_knowledge_base_contract_is_versioned(api: tuple[TestClient, ApplicationDatabase]) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}

    created = client.post(
        "/v1/knowledge-bases",
        headers=headers,
        json={"name": " 工作资料 ", "color": "blue"},
    )
    listed = client.get("/v1/knowledge-bases", headers=headers)

    assert created.status_code == 201
    assert created.json()["schema_version"] == 1
    assert created.json()["data"]["name"] == "工作资料"
    assert listed.json()["data"][0]["id"] == created.json()["data"]["id"]


def test_validation_errors_use_stable_envelope(api: tuple[TestClient, ApplicationDatabase]) -> None:
    client, _ = api
    response = client.post(
        "/v1/knowledge-bases",
        headers={"Authorization": "Bearer secret-install-token"},
        json={"name": "", "color": "blue"},
    )

    assert response.status_code == 422
    assert response.json() == {
        "error": {
            "code": "INVALID_REQUEST",
            "message": "请求内容无效。",
            "retryable": False,
        }
    }


def test_request_body_is_limited_to_two_mebibytes(
    api: tuple[TestClient, ApplicationDatabase],
) -> None:
    client, _ = api
    response = client.post(
        "/v1/search",
        headers={"Authorization": "Bearer secret-install-token"},
        content=b"x" * (2 * 1024 * 1024 + 1),
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"


def test_unexpected_errors_do_not_leak_local_details(
    api: tuple[TestClient, ApplicationDatabase],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _ = api

    def fail() -> list[object]:
        raise RuntimeError("C:/Users/asus/private-document.txt")

    services = client.app.state.services
    monkeypatch.setattr(services.catalog, "list_knowledge_bases", fail)
    safe_client = TestClient(client.app, raise_server_exceptions=False)
    response = safe_client.get(
        "/v1/knowledge-bases",
        headers={"Authorization": "Bearer secret-install-token"},
    )

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "本机服务暂时无法完成请求。",
            "retryable": True,
        }
    }
    assert "private-document" not in response.text


def test_conversation_history_endpoints_round_trip(
    api: tuple[TestClient, ApplicationDatabase],
) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}

    conversations = client.app.state.services.conversations
    conversation = conversations.create(("kb-1",), "合同的违约金是多少？")
    conversations.add_message(conversation.id, "user", "合同的违约金是多少？", "COMPLETED")
    conversations.add_message(
        conversation.id,
        "assistant",
        "违约金为合同总额的 5%。",
        "COMPLETED",
    )

    listed = client.get("/v1/conversations", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["data"]["items"][0]["title"] == "合同的违约金是多少？"

    detail = client.get(f"/v1/conversations/{conversation.id}", headers=headers)
    assert detail.status_code == 200
    assert [message["role"] for message in detail.json()["data"]] == [
        "user",
        "assistant",
    ]

    deleted = client.delete(f"/v1/conversations/{conversation.id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/v1/conversations/{conversation.id}", headers=headers).status_code == 404
    assert client.delete("/v1/conversations/missing", headers=headers).status_code == 404
    assert client.get("/v1/conversations", headers=headers).json()["data"]["total"] == 0


def test_scan_endpoints_list_roots_and_scan_selected_directories(
    api: tuple[TestClient, ApplicationDatabase],
    tmp_path: Path,
) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}

    roots = client.get("/v1/system/scan-roots", headers=headers)
    assert roots.status_code == 200
    payload = roots.json()["data"]
    labels = [item["label"] for item in payload["items"]]
    assert all(label in {"桌面", "文档", "下载"} for label in labels)
    if sys.platform == "win32":
        assert any(drive["path"].endswith(":\\") for drive in payload["drives"])
        assert all(drive["total_bytes"] > 0 for drive in payload["drives"])

    (tmp_path / "资料").mkdir()
    (tmp_path / "资料" / "说明.txt").write_text("hello", encoding="utf-8")
    scanned = client.post(
        "/v1/system/scan-documents",
        headers=headers,
        json={"roots": [str(tmp_path / "资料")]},
    )

    assert scanned.status_code == 200
    items = scanned.json()["data"]["items"]
    assert [item["path"] for item in items] == [str(tmp_path / "资料" / "说明.txt")]
    assert items[0]["size_bytes"] == 5
    assert items[0]["already_imported"] is False

    services = client.app.state.services
    services.catalog.create_knowledge_base("扫描测试库", "blue")
    services.catalog.upsert_document(
        services.catalog.list_knowledge_bases()[0].id,
        SourceDocument(
            id="doc-scan",
            path=tmp_path / "资料" / "说明.txt",
            media_type="text/plain",
            size_bytes=5,
            modified_ns=0,
            content_hash="hash",
        ),
    )
    rescanned = client.post(
        "/v1/system/scan-documents",
        headers=headers,
        json={"roots": [str(tmp_path / "资料")]},
    )
    assert rescanned.json()["data"]["items"][0]["already_imported"] is True

    missing = client.post(
        "/v1/system/reveal-path",
        headers=headers,
        json={"path": str(tmp_path / "not-exist.txt")},
    )
    assert missing.status_code == 404


def test_cloud_model_config_endpoints_round_trip(
    api: tuple[TestClient, ApplicationDatabase],
    tmp_path: Path,
) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}

    presets = client.get("/v1/cloud-model/presets", headers=headers)
    assert presets.status_code == 200
    labels = [item["id"] for item in presets.json()["data"]["items"]]
    assert {"dashscope", "deepseek", "zhipu", "minimax", "doubao", "custom"} <= set(labels)

    missing_status = client.get("/v1/cloud-model", headers=headers)
    assert missing_status.json()["data"]["configured"] is False

    # 启用但没给 Key → 明确拒绝
    denied = client.put(
        "/v1/cloud-model",
        headers=headers,
        json={
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "enabled": True,
        },
    )
    assert denied.status_code == 422

    # 未就绪时测试连接 → 422
    not_ready = client.post("/v1/cloud-model/test", headers=headers)
    assert not_ready.status_code == 422

    saved = client.put(
        "/v1/cloud-model",
        headers=headers,
        json={
            "provider": "deepseek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "enabled": True,
            "api_key": "sk-secret-9999",
        },
    )
    assert saved.status_code == 200
    payload = saved.json()["data"]
    assert payload["configured"] is True
    assert payload["enabled"] is True
    assert payload["key_preview"] == "***9999"
    assert "sk-secret-9999" not in saved.text

    deleted = client.delete("/v1/cloud-model", headers=headers)
    assert deleted.status_code == 204
    assert client.get("/v1/cloud-model", headers=headers).json()["data"]["has_key"] is False


def test_cloud_model_models_endpoint_lists_provider_models(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    cloud = CloudModelService(tmp_path / "config" / "cloud-model.json", MemoryCredentialVault())
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=UnusedAskService(),
        conversations=ConversationService(database),
        sources=SourceService(catalog, tmp_path / "indexes"),
        cloud_model=cloud,
    )
    client = TestClient(create_app(services, install_token="secret-install-token"))
    headers = {"Authorization": "Bearer secret-install-token"}
    try:
        # 什么都没配置 → 明确提示先填地址和 Key
        not_ready = client.post("/v1/cloud-model/models", headers=headers, json={})
        assert not_ready.status_code == 422
        assert not_ready.json()["error"]["code"] == "CLOUD_MODEL_NOT_READY"

        saved = client.put(
            "/v1/cloud-model",
            headers=headers,
            json={
                "provider": "zhipu",
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "model": "glm-4-flash",
                "enabled": False,
                "api_key": "sk-secret-8888",
            },
        )
        assert saved.status_code == 200

        # 成功路径（普通测试不访问网络，桩掉真实调用）
        cloud.available_models = lambda **_: ["glm-4-flash", "glm-4.5"]  # type: ignore[method-assign]
        listed = client.post("/v1/cloud-model/models", headers=headers, json={})
        assert listed.status_code == 200
        assert listed.json()["data"]["items"] == ["glm-4-flash", "glm-4.5"]

        # 服务商不支持 /models → 502，提示仍可手动填写
        def unsupported(**_: object) -> list[str]:
            raise MkbError(
                ErrorCode.MODEL_UNAVAILABLE,
                "该服务商未提供模型列表接口（HTTP 404），请手动填写模型名。",
            )

        cloud.available_models = unsupported  # type: ignore[method-assign]
        failed = client.post("/v1/cloud-model/models", headers=headers, json={})
        assert failed.status_code == 502
        assert "手动填写" in failed.json()["error"]["message"]
    finally:
        database.close()

def test_storage_endpoints_report_and_change_uploads_root(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    default_uploads = tmp_path / "data" / "uploads"
    storage = StorageService(
        tmp_path / "data" / "config" / "storage.json",
        catalog,
        default_uploads,
    )
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=UnusedAskService(),
        conversations=ConversationService(database),
        sources=SourceService(catalog, tmp_path / "indexes"),
        storage=storage,
    )
    client = TestClient(create_app(services, install_token="secret-install-token", uploads_dir=storage.uploads_root))
    headers = {"Authorization": "Bearer secret-install-token"}
    try:
        default_state = client.get("/v1/storage", headers=headers).json()["data"]
        assert default_state["is_default"] is True
        assert Path(default_state["uploads_root"]) == default_uploads

        # 相同位置 → 拒绝
        same = client.put("/v1/storage", headers=headers, json={"path": default_state["uploads_root"]})
        assert same.status_code == 422

        # 更换到新位置 → 后续上传落在新目录
        new_root = tmp_path / "docs" / "mkb"
        changed = client.put("/v1/storage", headers=headers, json={"path": str(new_root)})
        assert changed.status_code == 200
        payload = changed.json()["data"]
        assert Path(payload["uploads_root"]) == new_root.resolve()
        assert payload["is_default"] is False

        uploaded = client.post(
            "/v1/uploads",
            headers=headers,
            files={"files": ("测试.pdf", b"pdf", "application/pdf")},
        )
        assert uploaded.status_code == 200
        saved = uploaded.json()["data"]["paths"][0]
        assert str(new_root) in saved
        assert Path(saved).exists()
    finally:
        database.close()


def test_source_file_endpoints_stream_and_authorize(
    api: tuple[TestClient, ApplicationDatabase], tmp_path: Path
) -> None:
    client, database = api
    catalog = Catalog(database)
    kb = catalog.create_knowledge_base("资料库", "spruce")
    source_file = tmp_path / "docs" / "manual.pdf"
    source_file.parent.mkdir()
    source_file.write_bytes(b"%PDF-1.7 fake pdf bytes")
    document = catalog.upsert_document(
        kb.id,
        SourceDocument(
            id="doc-pdf-1",
            path=source_file,
            content_hash="hash-pdf",
            size_bytes=source_file.stat().st_size,
            modified_ns=source_file.stat().st_mtime_ns,
            media_type="application/pdf",
        ),
    )
    headers = {"Authorization": "Bearer secret-install-token"}

    streamed = client.get(f"/v1/sources/{document.id}/file", headers=headers)
    assert streamed.status_code == 200
    assert streamed.content == b"%PDF-1.7 fake pdf bytes"
    assert streamed.headers["content-type"].startswith("application/pdf")

    # iframe 预览带不了 Authorization 头，必须支持 ?token= 查询参数鉴权。
    by_query = client.get(f"/v1/sources/{document.id}/file?token=secret-install-token")
    assert by_query.status_code == 200
    assert by_query.content == streamed.content

    denied = client.get(f"/v1/sources/{document.id}/file?token=wrong-token")
    assert denied.status_code == 401

    opened_missing = client.post("/v1/sources/missing-doc/open", headers=headers)
    assert opened_missing.status_code == 404


def test_reminders_alive_without_service_returns_empty(
    api: tuple[TestClient, ApplicationDatabase],
) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}
    response = client.get("/v1/reminders/alive?ids=a,b", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["alive"] == []


def test_reminders_alive_empty_ids(
    api: tuple[TestClient, ApplicationDatabase],
) -> None:
    client, _ = api
    headers = {"Authorization": "Bearer secret-install-token"}
    response = client.get("/v1/reminders/alive?ids=", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["alive"] == []
