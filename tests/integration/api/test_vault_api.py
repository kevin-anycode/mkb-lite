"""保险箱 API：口令生命周期、423/409/400 语义、加密落盘与内容回读闭环。"""

import sqlite3
import time
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.vault import VaultService

# 测试用低轮数 KDF：只验证协议正确性，不付出 60 万轮的派生成本。
_TEST_ITERATIONS = 1_000


class _Harness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        with_vault: bool = True,
        auto_lock_seconds: int = 15 * 60,
    ) -> None:
        self.database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
        self.tmp_path = tmp_path
        catalog = Catalog(self.database)
        jobs = JobService(self.database)
        sources = SourceService(catalog, tmp_path / "indexes")
        self.vault_root = tmp_path / "vault"
        vault = (
            VaultService(
                self.database,
                self.vault_root,
                kdf_iterations=_TEST_ITERATIONS,
                auto_lock_seconds=auto_lock_seconds,
            )
            if with_vault
            else None
        )
        services = ApiServices(
            catalog=catalog,
            jobs=jobs,
            search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
            ask=None,  # type: ignore[arg-type]
            conversations=None,  # type: ignore[arg-type]
            sources=sources,
            vault=vault,
        )
        self.client = TestClient(create_app(services, install_token="local-secret"))
        self.headers = {"Authorization": "Bearer local-secret"}

    def setup_vault(self, password: str = "correct horse"):
        return self.client.post(
            "/v1/vault/setup", headers=self.headers, json={"password": password}
        )

    def unlock(self, password: str = "correct horse"):
        return self.client.post(
            "/v1/vault/unlock", headers=self.headers, json={"password": password}
        )

    def entries(self, parent_id: str | None = None):
        params = {"parent_id": parent_id} if parent_id else {}
        return self.client.get("/v1/vault/entries", headers=self.headers, params=params)

    def close(self) -> None:
        self.database.close()


def test_vault_requires_authorization(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        assert harness.client.get("/v1/vault/status").status_code == 401
        setup = harness.client.post("/v1/vault/setup", json={"password": "123456"})
        assert setup.status_code == 401
        assert harness.client.get("/v1/vault/entries").status_code == 401
        assert harness.client.get("/v1/vault/entries/abc/content").status_code == 401
    finally:
        harness.close()


def test_vault_unavailable_maps_to_503(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, with_vault=False)
    try:
        response = harness.client.get("/v1/vault/status", headers=harness.headers)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "VAULT_UNAVAILABLE"
    finally:
        harness.close()


def test_setup_weak_password_then_success_then_duplicate(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        weak = harness.setup_vault("123")
        assert weak.status_code == 400
        assert weak.json()["error"]["code"] == "VAULT_PASSWORD_TOO_WEAK"

        created = harness.setup_vault()
        assert created.status_code == 201
        assert created.json()["data"] == {
            "configured": True,
            "unlocked": True,
            "auto_lock_minutes": 15,
        }

        again = harness.setup_vault("another password")
        assert again.status_code == 400
        assert again.json()["error"]["code"] == "VAULT_ALREADY_CONFIGURED"
    finally:
        harness.close()


def test_lock_then_wrong_password_then_unlock(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        locked = harness.client.post("/v1/vault/lock", headers=harness.headers)
        assert locked.status_code == 200
        assert locked.json()["data"]["unlocked"] is False

        blocked = harness.entries()
        assert blocked.status_code == 423
        assert blocked.json()["error"]["code"] == "VAULT_LOCKED"

        wrong = harness.unlock("wrong password")
        assert wrong.status_code == 400
        assert wrong.json()["error"]["code"] == "VAULT_WRONG_PASSWORD"

        unlocked = harness.unlock()
        assert unlocked.status_code == 200
        assert unlocked.json()["data"]["unlocked"] is True
        assert harness.entries().status_code == 200
    finally:
        harness.close()


def test_unlock_before_setup_rejected(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        response = harness.unlock()
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "VAULT_NOT_CONFIGURED"
    finally:
        harness.close()


def test_folder_create_list_rename_and_conflict(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        created = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "合同"},
        )
        assert created.status_code == 201
        folder = created.json()["data"]
        assert folder["kind"] == "folder"
        assert folder["name"] == "合同"

        conflict = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": " 合同 "},
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "VAULT_NAME_CONFLICT"

        nested = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": folder["id"], "name": "2026"},
        )
        assert nested.status_code == 201

        listed = harness.entries().json()["data"]["items"]
        assert [item["name"] for item in listed] == ["合同"]

        renamed = harness.client.patch(
            f"/v1/vault/entries/{folder['id']}",
            headers=harness.headers,
            json={"name": "重要合同"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["data"]["name"] == "重要合同"
    finally:
        harness.close()


def test_upload_files_dedupe_and_content_roundtrip(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        folder = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "机密"},
        ).json()["data"]

        upload = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            params={"parent_id": folder["id"]},
            files=[
                ("files", ("薪资表.txt", b"salary secret", "text/plain")),
                ("files", ("薪资表.txt", b"salary secret 2", "text/plain")),
            ],
        )
        assert upload.status_code == 201
        data = upload.json()["data"]
        assert [item["name"] for item in data["items"]] == ["薪资表.txt", "薪资表 (2).txt"]
        assert data["skipped"] == []

        empty = harness.client.post("/v1/vault/files", headers=harness.headers)
        assert empty.status_code == 422

        first = data["items"][0]
        content = harness.client.get(
            f"/v1/vault/entries/{first['id']}/content", headers=harness.headers
        )
        assert content.status_code == 200
        assert content.content == b"salary secret"
        assert content.headers["content-type"].startswith("text/plain")
        assert content.headers["content-disposition"].startswith("inline")

        # ?token= 查询参数通道（iframe/新标签页预览用，带不了 Authorization 头）
        token_url = f"/v1/vault/entries/{first['id']}/content"
        via_token = harness.client.get(token_url, params={"token": "local-secret"})
        assert via_token.status_code == 200
        assert via_token.content == b"salary secret"
        denied = harness.client.get(token_url, params={"token": "wrong"})
        assert denied.status_code == 401
    finally:
        harness.close()


def test_locked_database_and_disk_leak_no_names(tmp_path: Path) -> None:
    """锁定后：SQLite 行与磁盘 blob 都不含明文名称/内容（静态加密目的）。"""
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "绝密目录"},
        )
        upload = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            files=[("files", ("绝密文件.txt", b"top secret payload", "text/plain"))],
        )
        assert upload.status_code == 201
        harness.client.post("/v1/vault/lock", headers=harness.headers)

        raw = sqlite3.connect(harness.tmp_path / "app.db")
        try:
            rows = raw.execute("SELECT name_blob FROM vault_entries").fetchall()
            assert rows, "应至少有一条 vault_entries 行"
            for (blob,) in rows:
                assert "绝密目录".encode() not in blob
                assert "绝密文件".encode() not in blob
        finally:
            raw.close()
        for blob_file in harness.vault_root.glob("*.bin"):
            payload = blob_file.read_bytes()
            assert b"top secret payload" not in payload
            assert "绝密文件".encode() not in payload
    finally:
        harness.close()


def test_move_file_and_folder_rules(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        folder_a = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "A"},
        ).json()["data"]
        folder_b = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "B"},
        ).json()["data"]
        file_entry = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            files=[("files", ("笔记.txt", b"note", "text/plain"))],
        ).json()["data"]["items"][0]

        moved = harness.client.post(
            f"/v1/vault/entries/{file_entry['id']}/move",
            headers=harness.headers,
            json={"parent_id": folder_a["id"]},
        )
        assert moved.status_code == 200
        assert moved.json()["data"]["parent_id"] == folder_a["id"]

        # 重名移动自动加序号：再传同名文件到 B，移到 A
        other = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            params={"parent_id": folder_b["id"]},
            files=[("files", ("笔记.txt", b"note 2", "text/plain"))],
        ).json()["data"]["items"][0]
        deduped = harness.client.post(
            f"/v1/vault/entries/{other['id']}/move",
            headers=harness.headers,
            json={"parent_id": folder_a["id"]},
        )
        assert deduped.status_code == 200
        assert deduped.json()["data"]["name"] == "笔记 (2).txt"

        # 文件夹移入自己的子目录被拒
        child = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": folder_a["id"], "name": "A1"},
        ).json()["data"]
        invalid = harness.client.post(
            f"/v1/vault/entries/{folder_a['id']}/move",
            headers=harness.headers,
            json={"parent_id": child["id"]},
        )
        assert invalid.status_code == 400
        assert invalid.json()["error"]["code"] == "VAULT_INVALID_MOVE"

        # folders 清单排除待移动条目的子树
        folders = harness.client.get(
            "/v1/vault/folders",
            headers=harness.headers,
            params={"exclude_id": folder_a["id"]},
        ).json()["data"]["items"]
        assert all(item["id"] != folder_a["id"] for item in folders)
        paths = [item["path"] for item in folders]
        assert "B" in paths
    finally:
        harness.close()


def test_delete_folder_cascades_and_removes_blobs(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault()
        folder = harness.client.post(
            "/v1/vault/folders",
            headers=harness.headers,
            json={"parent_id": None, "name": "待删"},
        ).json()["data"]
        upload = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            params={"parent_id": folder["id"]},
            files=[("files", ("内部.txt", b"inner", "text/plain"))],
        ).json()["data"]
        blob_files = list(harness.vault_root.glob("*.bin"))
        assert len(blob_files) == 1

        deleted = harness.client.delete(
            f"/v1/vault/entries/{folder['id']}", headers=harness.headers
        )
        assert deleted.status_code == 204
        assert not list(harness.vault_root.glob("*.bin"))
        missing = harness.client.get(
            f"/v1/vault/entries/{upload['items'][0]['id']}/content",
            headers=harness.headers,
        )
        assert missing.status_code == 404
        again = harness.client.delete(f"/v1/vault/entries/{folder['id']}", headers=harness.headers)
        assert again.status_code == 404
    finally:
        harness.close()


def test_change_password_keeps_content_readable(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        harness.setup_vault("old password")
        uploaded = harness.client.post(
            "/v1/vault/files",
            headers=harness.headers,
            files=[("files", ("档案.txt", b"classified", "text/plain"))],
        ).json()["data"]["items"][0]

        wrong = harness.client.put(
            "/v1/vault/password",
            headers=harness.headers,
            json={"current_password": "nope", "new_password": "new password"},
        )
        assert wrong.status_code == 400
        assert wrong.json()["error"]["code"] == "VAULT_WRONG_PASSWORD"

        changed = harness.client.put(
            "/v1/vault/password",
            headers=harness.headers,
            json={"current_password": "old password", "new_password": "new password"},
        )
        assert changed.status_code == 200

        harness.client.post("/v1/vault/lock", headers=harness.headers)
        old_rejected = harness.unlock("old password")
        assert old_rejected.status_code == 400
        assert harness.unlock("new password").status_code == 200

        content = harness.client.get(
            f"/v1/vault/entries/{uploaded['id']}/content", headers=harness.headers
        )
        assert content.status_code == 200
        assert content.content == b"classified"
    finally:
        harness.close()


def test_idle_auto_lock(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, auto_lock_seconds=0)
    try:
        assert harness.setup_vault().json()["data"]["unlocked"] is True
        time.sleep(0.01)
        status = harness.client.get("/v1/vault/status", headers=harness.headers)
        assert status.json()["data"]["unlocked"] is False
        locked_list = harness.entries()
        assert locked_list.status_code == 423
    finally:
        harness.close()
