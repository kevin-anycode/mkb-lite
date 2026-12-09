import hashlib
import json
import threading
import time
from pathlib import Path

import httpx

from mkb_core.models.catalog import ExperienceProfile, ModelCatalog
from mkb_core.models.downloader import ResumableDownloader
from mkb_core.models.installation import InstallationService, InstallationState
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase


def _catalog(content: bytes) -> ModelCatalog:
    return ModelCatalog.model_validate(
        {
            "catalog_version": 1,
            "components": [
                {
                    "id": "test-runtime",
                    "version": "1.0.0",
                    "label": "本地 AI",
                    "license": "MIT",
                    "files": [
                        {
                            "path": "runtime.bin",
                            "size_bytes": len(content),
                            "sha256": hashlib.sha256(content).hexdigest(),
                            "mirrors": ["https://models.example.test/runtime.bin"],
                        }
                    ],
                }
            ],
            "profiles": [
                {
                    "profile": "FAST",
                    "label": "快速",
                    "component_ids": ["test-runtime"],
                    "install_bytes": len(content),
                    "available": True,
                },
                {
                    "profile": "BALANCED",
                    "label": "均衡",
                    "component_ids": ["test-runtime"],
                    "install_bytes": len(content),
                    "available": True,
                },
                {
                    "profile": "QUALITY",
                    "label": "高质量",
                    "component_ids": [],
                    "install_bytes": 0,
                    "available": False,
                },
            ],
        }
    )


def wait_for_terminal(service: InstallationService) -> InstallationState:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = service.status()
        if state.status in {"READY", "FAILED", "PAUSED"}:
            return state
        time.sleep(0.01)
    raise AssertionError("installation did not reach a terminal state")


def test_installation_verifies_package_and_atomically_activates(tmp_path: Path) -> None:
    content = b"local runtime"
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    activated: list[dict[str, Path]] = []
    downloader = ResumableDownloader(
        httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))
        ),
        allowed_hosts={"models.example.test"},
    )
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        downloader,
        disk_free=lambda: 10 * 1024**3,
        on_activate=activated.append,
    )

    started = service.start(ExperienceProfile.FAST)
    completed = wait_for_terminal(service)

    assert started.status in {"PENDING", "DOWNLOADING"}
    assert completed.status == "READY"
    assert completed.bytes_downloaded == len(content)
    assert completed.ai_available is True
    package = tmp_path / "models" / "packages" / "test-runtime" / "1.0.0"
    assert (package / "runtime.bin").read_bytes() == content
    active = json.loads((tmp_path / "models" / "active.json").read_text(encoding="utf-8"))
    assert active == {"test-runtime": "1.0.0"}
    assert activated == [{"test-runtime": package}]
    database.close()


def test_hash_failure_never_activates_partial_package(tmp_path: Path) -> None:
    expected = b"expected"
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    downloader = ResumableDownloader(
        httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"corrupt!"))
        ),
        allowed_hosts={"models.example.test"},
    )
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(expected),
        downloader,
        disk_free=lambda: 10 * 1024**3,
    )

    service.start(ExperienceProfile.FAST)
    failed = wait_for_terminal(service)

    assert failed.status == "FAILED"
    assert failed.ai_available is False
    assert not (tmp_path / "models" / "active.json").exists()
    assert not (tmp_path / "models" / "packages" / "test-runtime" / "1.0.0").exists()
    database.close()


def test_insufficient_disk_is_reported_before_network_download(tmp_path: Path) -> None:
    content = b"model"
    requests = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(200, content=content)

    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        ResumableDownloader(
            httpx.Client(transport=httpx.MockTransport(handler)),
            allowed_hosts={"models.example.test"},
        ),
        disk_free=lambda: 1,
    )

    state = service.start(ExperienceProfile.FAST)

    assert state.status == "FAILED"
    assert state.error_code == "DISK_SPACE_LOW"
    assert requests == 0
    database.close()


def test_remove_keeps_application_database_and_knowledge_data(tmp_path: Path) -> None:
    content = b"local runtime"
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    Catalog(database).create_knowledge_base("工作", "blue")
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        ResumableDownloader(
            httpx.Client(
                transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))
            ),
            allowed_hosts={"models.example.test"},
        ),
        disk_free=lambda: 10 * 1024**3,
    )
    service.start(ExperienceProfile.FAST)
    assert wait_for_terminal(service).status == "READY"

    removed = service.remove()

    assert removed.status == "NOT_INSTALLED"
    assert database.execute("SELECT COUNT(*) FROM knowledge_bases").fetchone()[0] == 1
    assert not (tmp_path / "models" / "active.json").exists()
    database.close()


def test_failed_installation_can_retry_without_recreating_service(tmp_path: Path) -> None:
    content = b"local runtime"
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, content=b"corrupt data!" if attempts == 1 else content)

    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        ResumableDownloader(
            httpx.Client(transport=httpx.MockTransport(handler)),
            allowed_hosts={"models.example.test"},
        ),
        disk_free=lambda: 10 * 1024**3,
    )
    service.start(ExperienceProfile.FAST)
    assert wait_for_terminal(service).status == "FAILED"

    service.retry()

    assert wait_for_terminal(service).status == "READY"
    assert attempts == 2
    database.close()


def test_interrupted_installation_resumes_when_service_is_recreated(tmp_path: Path) -> None:
    content = b"local runtime"
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    database.execute(
        """
        UPDATE model_installation
        SET status = 'DOWNLOADING', profile = 'FAST', bytes_total = ?, updated_at = ?
        WHERE singleton_id = 1
        """,
        (len(content), "before restart"),
    )

    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        ResumableDownloader(
            httpx.Client(
                transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))
            ),
            allowed_hosts={"models.example.test"},
        ),
        disk_free=lambda: 10 * 1024**3,
    )

    assert wait_for_terminal(service).status == "READY"
    database.close()


def test_installation_pauses_and_resumes_from_partial_file(tmp_path: Path) -> None:
    content = b"0123456789"
    first_block_sent = threading.Event()

    class SlowStream(httpx.SyncByteStream):
        def __iter__(self):  # type: ignore[no-untyped-def]
            yield content[:4]
            first_block_sent.set()
            time.sleep(0.2)
            yield content[4:]

    def handler(request: httpx.Request) -> httpx.Response:
        range_header = request.headers.get("Range")
        if range_header:
            offset = int(range_header.removeprefix("bytes=").removesuffix("-"))
            return httpx.Response(
                206,
                content=content[offset:],
                headers={"Content-Range": f"bytes {offset}-9/10"},
            )
        return httpx.Response(200, stream=SlowStream())

    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = InstallationService(
        database,
        tmp_path / "models",
        _catalog(content),
        ResumableDownloader(
            httpx.Client(transport=httpx.MockTransport(handler)),
            allowed_hosts={"models.example.test"},
            chunk_size=4,
        ),
        disk_free=lambda: 10 * 1024**3,
    )
    service.start(ExperienceProfile.FAST)
    assert first_block_sent.wait(timeout=2)

    paused = service.pause()

    assert paused.status == "PAUSED"
    partial = (
        tmp_path
        / "models"
        / "downloads"
        / "test-runtime"
        / "1.0.0"
        / "runtime.bin.part"
    )
    assert partial.exists()
    service.resume()
    assert wait_for_terminal(service).status == "READY"
    database.close()
