"""安装状态里的模型清单：用户据此知道内嵌的是什么模型。"""

import hashlib
from pathlib import Path

import httpx

from mkb_core.models.catalog import ExperienceProfile, ModelCatalog
from mkb_core.models.downloader import ResumableDownloader
from mkb_core.models.installation import InstallationService
from mkb_core.service.database import ApplicationDatabase


def _catalog() -> ModelCatalog:
    content = b"model weights"
    file = {
        "path": "qwen3.gguf",
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "mirrors": ["https://models.example.test/qwen3.gguf"],
    }
    return ModelCatalog.model_validate(
        {
            "catalog_version": 1,
            "components": [
                {
                    "id": "local-runtime",
                    "version": "llama-test-cpu",
                    "label": "本地运行组件",
                    "license": "MIT",
                    "platform": "windows",
                    "files": [file],
                },
                {
                    "id": "local-embedding",
                    "version": "bge-small-zh-v1.5-fastembed",
                    "label": "本地搜索能力",
                    "display_name": "BGE-small-zh-v1.5",
                    "license": "MIT",
                    "files": [file],
                },
                {
                    "id": "local-generation",
                    "version": "qwen3-4b-instruct-2507-q4-k-m",
                    "label": "本地问答能力",
                    "display_name": "Qwen3-4B-Instruct-2507",
                    "license": "Apache-2.0",
                    "files": [file],
                },
            ],
            "profiles": [
                {
                    "profile": "FAST",
                    "label": "快速",
                    "component_ids": [
                        "local-runtime",
                        "local-embedding",
                        "local-generation",
                    ],
                    "install_bytes": len(content) * 3,
                    "available": True,
                }
            ],
        }
    )


def _service(tmp_path: Path, content: bytes) -> InstallationService:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    downloader = ResumableDownloader(
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content))),
        allowed_hosts={"models.example.test"},
    )
    return InstallationService(
        database,
        tmp_path / "models",
        _catalog(),
        downloader,
        disk_free=lambda: 10 * 1024**3,
    )


def test_status_lists_model_names_for_known_profile(tmp_path: Path) -> None:
    content = b"model weights"
    service = _service(tmp_path, content)
    state = service.status()
    assert [(model.id, model.name, model.role) for model in state.models] == [
        ("local-embedding", "BGE-small-zh-v1.5", "本地搜索能力"),
        ("local-generation", "Qwen3-4B-Instruct-2507", "本地问答能力"),
    ]


def test_status_falls_back_to_catalog_profile_when_row_empty(tmp_path: Path) -> None:
    # NOT_INSTALLED（profile 为空）时按内置目录里的可用档给出模型清单。
    service = _service(tmp_path, b"model weights")
    state = service.status()
    assert state.profile is None
    assert state.status == "NOT_INSTALLED"
    assert [model.name for model in state.models] == [
        "BGE-small-zh-v1.5",
        "Qwen3-4B-Instruct-2507",
    ]


def test_status_models_empty_when_profile_unknown(tmp_path: Path) -> None:
    service = _service(tmp_path, b"model weights")
    # 直接改库把档位置成目录里不存在的档，模拟脏数据（不启动下载线程，无竞态）。
    service._database.execute("UPDATE model_installation SET profile = 'QUALITY'")
    state = service.status()
    assert state.profile is ExperienceProfile.QUALITY
    assert state.models == ()
