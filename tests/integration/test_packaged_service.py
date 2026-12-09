import json
import queue
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[2]
PACKAGED_SERVICE = ROOT / "apps" / "desktop" / "src-tauri" / "binaries" / "mkb-service.exe"

pytestmark = pytest.mark.skipif(
    not PACKAGED_SERVICE.exists(),
    reason="packaged mkb-service.exe has not been built",
)


def _startup_line(process: subprocess.Popen[bytes]) -> dict[str, object]:
    lines: queue.Queue[bytes] = queue.Queue()
    reader = threading.Thread(
        target=lambda: [
            lines.put(line)
            for line in iter(process.stdout.readline, b"")  # type: ignore[union-attr]
        ],
        daemon=True,
    )
    reader.start()
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        try:
            line = lines.get(timeout=1.0)
        except queue.Empty:
            if process.poll() is not None:
                break
            continue
        text = line.decode("utf-8", errors="replace").strip()
        if not text.startswith("{"):
            continue
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            continue
    raise AssertionError("service did not emit a JSON startup line within the deadline")


def test_packaged_service_serves_model_catalog_and_migration(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    process = subprocess.Popen(
        [
            str(PACKAGED_SERVICE),
            "serve",
            "--data-root",
            str(data_root),
            "--port",
            "0",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        startup = _startup_line(process)
        port = int(startup["port"])
        assert int(startup["schema_version"]) >= 3

        token_path = data_root / "private" / "install-token"
        deadline = time.monotonic() + 30.0
        while not token_path.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        token = token_path.read_text(encoding="utf-8")
        assert len(token) >= 32

        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30.0) as client:
            catalog = client.get(
                "/v1/model-catalog",
                headers={"Authorization": f"Bearer {token}"},
            )
            installation = client.get(
                "/v1/model-installation",
                headers={"Authorization": f"Bearer {token}"},
            )
            upload = client.post(
                "/v1/uploads",
                headers={"Authorization": f"Bearer {token}"},
                files={"files": ("拖入测试.txt", b"upload wiring check", "text/plain")},
            )

        assert catalog.status_code == 200
        assert catalog.json()["schema_version"] == 1
        profiles = catalog.json()["data"]["profiles"]
        assert {profile["profile"] for profile in profiles} >= {"FAST", "BALANCED", "QUALITY"}

        assert installation.status_code == 200
        installation_payload = installation.json()["data"]
        assert installation_payload["status"] in {"NOT_INSTALLED", "PENDING"}
        assert installation_payload["ai_available"] is False

        # 拖拽/浏览器上传依赖该端点，服务宿主必须正确接线 uploads_dir。
        assert upload.status_code == 200
        uploaded_paths = upload.json()["data"]["paths"]
        assert len(uploaded_paths) == 1
        assert Path(uploaded_paths[0]).name == "拖入测试.txt"
        assert Path(uploaded_paths[0]).read_bytes() == b"upload wiring check"
    finally:
        process.kill()
        process.wait(timeout=30)


def test_packaged_service_version_matches_package() -> None:
    from mkb_core import __version__

    output = subprocess.run(
        [str(PACKAGED_SERVICE), "version"],
        capture_output=True,
        check=True,
        timeout=120,
    )
    assert output.stdout.decode("utf-8").strip() == __version__
