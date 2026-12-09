import hashlib
import json
from pathlib import Path

from mkb_core.models.catalog import (
    CatalogComponent,
    CatalogFile,
    CatalogProfile,
    ExperienceProfile,
    ModelCatalog,
)
from mkb_core.models.installation import InstallationService
from mkb_core.service.database import ApplicationDatabase

_CHAT_CONTENT = b"tiny fake gguf payload for tests"
_CHAT_SHA = hashlib.sha256(_CHAT_CONTENT).hexdigest()


def _catalog() -> ModelCatalog:
    return ModelCatalog(
        catalog_version=1,
        components=(
            CatalogComponent(
                id="local-runtime",
                version="test-runtime",
                label="运行组件",
                license="MIT",
                files=(
                    CatalogFile(
                        path="llama-b10964.zip",
                        size_bytes=100,
                        sha256="0" * 64,
                        mirrors=("https://example.com/runtime.zip",),
                        archive="zip",
                    ),
                ),
            ),
            CatalogComponent(
                id="local-embedding",
                version="test-embedding",
                label="搜索组件",
                license="MIT",
                files=(
                    CatalogFile(
                        path="fast-embed.tar.gz",
                        size_bytes=100,
                        sha256="0" * 64,
                        mirrors=("https://example.com/embed.tar.gz",),
                        archive="tar.gz",
                    ),
                ),
            ),
            CatalogComponent(
                id="local-generation",
                version="test-generation",
                label="问答组件",
                license="Apache-2.0",
                files=(
                    CatalogFile(
                        path="chat.gguf",
                        size_bytes=len(_CHAT_CONTENT),
                        sha256=_CHAT_SHA,
                        mirrors=("https://example.com/chat.gguf",),
                        archive="none",
                    ),
                ),
            ),
        ),
        profiles=(
            CatalogProfile(
                profile=ExperienceProfile.BALANCED,
                label="均衡",
                component_ids=("local-runtime", "local-embedding", "local-generation"),
                install_bytes=300,
                available=True,
            ),
        ),
    )


def _bundle(tmp_path: Path, *, chat_content: bytes = _CHAT_CONTENT) -> Path:
    packages = tmp_path / "bundle" / "packages"
    (packages / "local-runtime/test-runtime").mkdir(parents=True)
    (packages / "local-runtime/test-runtime/llama-server.exe").write_bytes(b"runtime")
    (packages / "local-embedding/test-embedding").mkdir(parents=True)
    (packages / "local-embedding/test-embedding/model.onnx").write_bytes(b"embedding")
    (packages / "local-generation/test-generation").mkdir(parents=True)
    (packages / "local-generation/test-generation/chat.gguf").write_bytes(chat_content)
    return packages


def _service(tmp_path: Path) -> tuple[InstallationService, Path, list[dict[str, Path]]]:
    database = ApplicationDatabase.open(tmp_path / "mkb.db", tmp_path / "backups")
    models_root = tmp_path / "models"
    activated: list[dict[str, Path]] = []
    service = InstallationService(
        database,
        models_root,
        _catalog(),
        None,  # type: ignore[arg-type]  # bundle import never downloads
        disk_free=lambda: 10_000_000_000,
        on_activate=activated.append,
    )
    return service, models_root, activated


def test_bundle_import_activates_and_persists(tmp_path: Path) -> None:
    service, models_root, activated = _service(tmp_path)
    packages_root = _bundle(tmp_path)

    state = service.install_from_bundle(packages_root)

    assert state.status == "READY"
    assert state.profile is ExperienceProfile.BALANCED
    assert state.ai_available is True
    assert state.bytes_total >= len(_CHAT_CONTENT)

    assert len(activated) == 1
    assert set(activated[0]) == {"local-runtime", "local-embedding", "local-generation"}
    assert (activated[0]["local-generation"] / "chat.gguf").read_bytes() == _CHAT_CONTENT

    active = json.loads((models_root / "active.json").read_text(encoding="utf-8"))
    assert active["local-generation"] == "test-generation"
    manifest = json.loads(
        (
            models_root
            / "packages"
            / "local-generation"
            / "test-generation"
            / "install-manifest.json"
        ).read_text(encoding="utf-8")
    )
    assert manifest["component_id"] == "local-generation"

    # A second import is a no-op while READY.
    again = service.install_from_bundle(packages_root)
    assert again.status == "READY"
    assert len(activated) == 1


def test_bundle_hash_mismatch_fails_safely(tmp_path: Path) -> None:
    service, models_root, _ = _service(tmp_path)
    packages_root = _bundle(tmp_path, chat_content=b"tampered payload")

    state = service.install_from_bundle(packages_root)

    assert state.status == "FAILED"
    assert state.error_code == "BUNDLE_IMPORT_FAILED"
    assert not (models_root / "active.json").exists()


def test_bundle_missing_component_fails(tmp_path: Path) -> None:
    service, _, _ = _service(tmp_path)
    packages_root = _bundle(tmp_path)
    (packages_root / "local-embedding").mkdir(parents=True, exist_ok=True)

    import shutil

    shutil.rmtree(packages_root / "local-embedding" / "test-embedding")

    state = service.install_from_bundle(packages_root)
    assert state.status == "FAILED"
    assert state.error_code == "BUNDLE_IMPORT_FAILED"


def test_bundle_inline_files_fill_missing_loose_files(tmp_path: Path) -> None:
    """散文件布局下，内置包缺失的 inline 文件（refs/main）由目录内容补齐。"""
    service, models_root, activated = _service(tmp_path)
    packages_root = _bundle(tmp_path)

    # 模拟新版嵌入组件：快照目录带散文件，但没有 refs/main（由 inline 补）。
    embedding = packages_root / "local-embedding/test-embedding"
    embedding.mkdir(parents=True, exist_ok=True)
    snapshot = embedding / "models--Qdrant--bge-small-zh-v1.5/snapshots/46fbe35"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_bytes(b"embedding")

    catalog = _catalog()
    embedding_component = catalog.components[1].model_copy(
        update={
            "files": (
                CatalogFile(
                    path="models--Qdrant--bge-small-zh-v1.5/snapshots/46fbe35/config.json",
                    size_bytes=len(b"embedding"),
                    sha256=hashlib.sha256(b"embedding").hexdigest(),
                    mirrors=("https://example.com/config.json",),
                ),
                CatalogFile(
                    path="models--Qdrant--bge-small-zh-v1.5/refs/main",
                    size_bytes=40,
                    sha256=hashlib.sha256(("4" * 40).encode()).hexdigest(),
                    mirrors=("https://example.com/refs/main",),
                    inline="4" * 40,
                ),
            ),
        },
    )
    loose_catalog = catalog.model_copy(
        update={
            "components": (
                catalog.components[0],
                embedding_component,
                catalog.components[2],
            )
        }
    )
    database = ApplicationDatabase.open(tmp_path / "mkb.db", tmp_path / "backups")
    loose = InstallationService(
        database,
        models_root,
        loose_catalog,
        None,  # type: ignore[arg-type]  # bundle import never downloads
        disk_free=lambda: 10_000_000_000,
        on_activate=activated.append,
    )

    state = loose.install_from_bundle(packages_root)

    assert state.status == "READY"
    staged_ref = (
        models_root
        / "packages"
        / "local-embedding"
        / "test-embedding"
        / "models--Qdrant--bge-small-zh-v1.5"
        / "refs"
        / "main"
    )
    assert staged_ref.read_text(encoding="utf-8") == "4" * 40


def test_bundle_import_joins_split_model_parts(tmp_path: Path) -> None:
    service, models_root, activated = _service(tmp_path)
    packages_root = _bundle(tmp_path)
    whole = packages_root / "local-generation/test-generation/chat.gguf"
    content = whole.read_bytes()
    whole.unlink()
    generation = packages_root / "local-generation/test-generation"
    middle = len(content) // 2
    (generation / "chat.gguf.part-000").write_bytes(content[:middle])
    (generation / "chat.gguf.part-001").write_bytes(content[middle:])

    state = service.install_from_bundle(packages_root)

    assert state.status == "READY"
    staged = (
        models_root / "packages" / "local-generation" / "test-generation" / "chat.gguf"
    )
    assert staged.read_bytes() == content
    assert list(
        (models_root / "packages" / "local-generation" / "test-generation").glob("*.part-*")
    ) == []
    assert activated and (activated[0]["local-generation"] / "chat.gguf").is_file()


def test_bundle_import_rejects_corrupted_parts(tmp_path: Path) -> None:
    service, models_root, _ = _service(tmp_path)
    packages_root = _bundle(tmp_path)
    whole = packages_root / "local-generation/test-generation/chat.gguf"
    content = whole.read_bytes()
    whole.unlink()
    generation = packages_root / "local-generation/test-generation"
    (generation / "chat.gguf.part-000").write_bytes(content[:-1])
    (generation / "chat.gguf.part-001").write_bytes(b"x")

    state = service.install_from_bundle(packages_root)

    assert state.status == "FAILED"
    assert state.error_code == "BUNDLE_IMPORT_FAILED"
    assert not (models_root / "active.json").exists()


def test_bundle_import_upgrades_active_models_when_versions_change(
    tmp_path: Path,
) -> None:
    """READY 时内置目录版本变化（应用升级换模型）也应重新导入热激活。"""
    service, models_root, activated = _service(tmp_path)
    packages_root = _bundle(tmp_path)
    assert service.install_from_bundle(packages_root).status == "READY"
    assert len(activated) == 1
    runtime_target = models_root / "packages" / "local-runtime" / "test-runtime"
    runtime_mtime = runtime_target.stat().st_mtime_ns

    # 模拟新版本安装包：问答组件换版本目录与文件内容（哈希同步更新），
    # runtime/embedding 不变。
    new_chat = b"new generation model payload"
    (
        packages_root
        / "local-generation"
        / "test-generation-v2"
    ).mkdir(parents=True)
    (
        packages_root
        / "local-generation"
        / "test-generation-v2"
        / "chat.gguf"
    ).write_bytes(new_chat)
    catalog = _catalog()
    generation_component = catalog.components[2].model_copy(
        update={
            "version": "test-generation-v2",
            "files": (
                catalog.components[2]
                .files[0]
                .model_copy(
                    update={
                        "sha256": hashlib.sha256(new_chat).hexdigest(),
                        "size_bytes": len(new_chat),
                    }
                ),
            ),
        }
    )
    upgraded_catalog = catalog.model_copy(
        update={
            "components": (
                catalog.components[0],
                catalog.components[1],
                generation_component,
            )
        }
    )
    database = ApplicationDatabase.open(tmp_path / "mkb.db", tmp_path / "backups")
    upgraded = InstallationService(
        database,
        models_root,
        upgraded_catalog,
        None,  # type: ignore[arg-type]  # bundle import never downloads
        disk_free=lambda: 10_000_000_000,
        on_activate=activated.append,
    )

    state = upgraded.install_from_bundle(packages_root)

    assert state.status == "READY"
    assert len(activated) == 2
    assert (
        activated[1]["local-generation"] / "chat.gguf"
    ).read_bytes() == new_chat
    active = json.loads((models_root / "active.json").read_text(encoding="utf-8"))
    assert active["local-generation"] == "test-generation-v2"
    # 未变化的组件（runtime）不重拷：目录 mtime 保持首次导入的值。
    assert runtime_target.stat().st_mtime_ns == runtime_mtime
