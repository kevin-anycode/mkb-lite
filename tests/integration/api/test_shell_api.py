"""右键集成 API：401/503、202 全链路（含真实任务）、探针键注册表真实变化。"""

import contextlib
import winreg
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.shell_actions import ShellActionService
from mkb_core.service.shell_integration import ShellIntegrationService

PROBE_PREFIX = "MKBTest"
PROBE_KEYS = tuple(
    rf"Software\Classes\{target}\shell\MKBTest.MKB.{verb}"
    for target in ("*", "Directory")
    for verb in ("Import", "Search")
)


def _cleanup_probe_keys() -> None:
    for key_path in PROBE_KEYS:
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{key_path}\command")
        with contextlib.suppress(FileNotFoundError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)


class _Harness:
    """真实 database/catalog/jobs：全链路动作落库与任务可见。"""

    def __init__(
        self,
        tmp_path: Path,
        *,
        with_shell: bool = True,
        with_integration: bool = True,
    ) -> None:
        self.database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
        self.tmp_path = tmp_path
        catalog = Catalog(self.database)
        self.catalog = catalog
        jobs = JobService(self.database)
        self.jobs = jobs
        script_path = tmp_path / "mkb-shell.ps1"
        script_path.write_text("# probe", encoding="utf-8")
        self.script_path = script_path
        shell_actions = (
            ShellActionService(self.database, catalog, jobs) if with_shell else None
        )
        shell_integration = (
            ShellIntegrationService(
                key_prefix=PROBE_PREFIX,
                script_path=script_path,
                exe_path=tmp_path / "mkb-service.exe",
            )
            if with_integration
            else None
        )
        services = ApiServices(
            catalog=catalog,
            jobs=jobs,
            search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
            ask=None,  # type: ignore[arg-type]
            conversations=None,  # type: ignore[arg-type]
            sources=None,  # type: ignore[arg-type]
            shell_actions=shell_actions,
            shell_integration=shell_integration,
        )
        self.client = TestClient(create_app(services, install_token="local-secret"))
        self.headers = {"Authorization": "Bearer local-secret"}

    def close(self) -> None:
        self.client.close()
        self.database.close()


def test_shell_endpoints_require_authorization(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        create = harness.client.post(
            "/v1/shell/actions", json={"kind": "import", "paths": ["C:/x.txt"]}
        )
        assert create.status_code == 401
        assert harness.client.get("/v1/shell/actions/any").status_code == 401
        assert harness.client.post("/v1/shell/actions/any/consume").status_code == 401
        assert harness.client.get("/v1/shell-integration").status_code == 401
        assert harness.client.post("/v1/shell-integration/install").status_code == 401
        assert harness.client.post("/v1/shell-integration/uninstall").status_code == 401
    finally:
        harness.close()


def test_shell_actions_unavailable_maps_to_503(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, with_shell=False, with_integration=False)
    try:
        response = harness.client.post(
            "/v1/shell/actions",
            json={"kind": "import", "paths": ["C:/x.txt"]},
            headers=harness.headers,
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "SHELL_ACTIONS_UNAVAILABLE"
        get_any = harness.client.get("/v1/shell/actions/any", headers=harness.headers)
        assert get_any.status_code == 503
        assert (
            harness.client.get("/v1/shell-integration", headers=harness.headers).status_code
            == 503
        )
        assert response.json()["error"]["retryable"] is False
    finally:
        harness.close()


def test_import_action_full_chain_creates_visible_job(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        response = harness.client.post(
            "/v1/shell/actions",
            json={"kind": "import", "paths": ["C:/docs/合同.pdf"]},
            headers=harness.headers,
        )
        assert response.status_code == 202
        action = response.json()["data"]
        assert action["kind"] == "import"
        assert action["status"] == "pending"
        assert action["job_id"]

        # 任务中心轮询同款接口立即可见（total_items=1，条目创建时即落库）。
        job_response = harness.client.get(
            f"/v1/jobs/{action['job_id']}", headers=harness.headers
        )
        assert job_response.status_code == 200
        assert job_response.json()["data"]["total_items"] == 1

        fetched = harness.client.get(
            f"/v1/shell/actions/{action['id']}", headers=harness.headers
        )
        assert fetched.status_code == 200
        consumed = harness.client.post(
            f"/v1/shell/actions/{action['id']}/consume", headers=harness.headers
        )
        assert consumed.status_code == 200
        assert consumed.json()["data"]["status"] == "consumed"
    finally:
        harness.close()


def test_search_action_derives_query_and_consumes(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        response = harness.client.post(
            "/v1/shell/actions",
            json={"kind": "search", "paths": ["C:/docs/季度报告 final.pdf"]},
            headers=harness.headers,
        )
        assert response.status_code == 202
        action = response.json()["data"]
        assert action["query"] == "季度报告 final"
        assert action["job_id"] is None

        missing = harness.client.get(
            "/v1/shell/actions/no-such-id", headers=harness.headers
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "SHELL_ACTION_NOT_FOUND"
    finally:
        harness.close()


def test_shell_action_body_validation(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        empty = harness.client.post(
            "/v1/shell/actions", json={"kind": "import", "paths": []}, headers=harness.headers
        )
        assert empty.status_code == 422
        too_many = harness.client.post(
            "/v1/shell/actions",
            json={"kind": "import", "paths": [f"C:/x/{i}.txt" for i in range(201)]},
            headers=harness.headers,
        )
        assert too_many.status_code == 422
        bad_kind = harness.client.post(
            "/v1/shell/actions",
            json={"kind": "copy", "paths": ["C:/x.txt"]},
            headers=harness.headers,
        )
        assert bad_kind.status_code == 422
    finally:
        harness.close()


def test_shell_integration_install_status_uninstall_roundtrip(tmp_path: Path) -> None:
    """探针键（MKBTest 前缀）在真实 HKCU 上完成 install → status → uninstall。"""
    _cleanup_probe_keys()
    harness = _Harness(tmp_path)
    try:
        before = harness.client.get("/v1/shell-integration", headers=harness.headers)
        assert before.status_code == 200
        assert before.json()["data"]["installed"] is False
        assert before.json()["data"]["script_found"] is True
        assert before.json()["data"]["keys_total"] == 4

        installed = harness.client.post(
            "/v1/shell-integration/install", headers=harness.headers
        )
        assert installed.status_code == 200
        payload = installed.json()["data"]
        assert payload["installed"] is True
        assert payload["keys_present"] == 4
        assert "加入文件库" in payload["labels"]
        assert "mkb-shell.ps1" in payload["command_preview"]
        # 注册表真实变化（探针键存在）。
        for key_path in PROBE_KEYS:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path).Close()

        removed = harness.client.post(
            "/v1/shell-integration/uninstall", headers=harness.headers
        )
        assert removed.status_code == 200
        assert removed.json()["data"]["installed"] is False
        assert removed.json()["data"]["keys_present"] == 0
    finally:
        harness.close()
        _cleanup_probe_keys()
