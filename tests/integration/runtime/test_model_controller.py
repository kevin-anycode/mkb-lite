from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.runtime.model_controller import RuntimeModelController, rebuild_existing_indexes
from mkb_core.storage.sqlite_store import SqliteStore


class FakeEmbedding:
    @property
    def dimension(self) -> int:
        return 2

    def embed(self, texts: Sequence[str]) -> NDArray[np.float32]:
        return np.asarray([[float(len(text)), 1.0] for text in texts], dtype=np.float32)


class FakeGeneration:
    def __init__(self, value: str) -> None:
        self.value = value

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, user, timeout_s
        return self.value


class FakeHost:
    def __init__(self, status: str, base_url: str = "http://127.0.0.1:43123") -> None:
        self.start_status = status
        self.base_url = base_url
        self.stopped = False

    def start(self) -> str:
        return self.start_status

    def stop(self) -> None:
        self.stopped = True


def package_layout(root: Path) -> dict[str, Path]:
    runtime = root / "packages" / "local-runtime" / "1"
    embedding = root / "packages" / "local-embedding" / "1"
    generation = root / "packages" / "local-generation" / "1"
    runtime.mkdir(parents=True)
    embedding.mkdir(parents=True)
    generation.mkdir(parents=True)
    (runtime / "llama-server.exe").write_bytes(b"exe")
    (embedding / "fast-bge-small-zh-v1.5").mkdir()
    (generation / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf").write_bytes(b"model")
    return {
        "local-runtime": runtime,
        "local-embedding": embedding,
        "local-generation": generation,
    }


def test_managed_providers_become_available_after_atomic_activation(tmp_path: Path) -> None:
    host = FakeHost("READY")
    controller = RuntimeModelController(
        tmp_path / "models",
        tmp_path / "logs",
        embedding_factory=lambda _: FakeEmbedding(),
        host_factory=lambda executable, model, logs: host,
        generation_factory=lambda base_url: FakeGeneration(base_url),
    )
    with pytest.raises(MkbError) as unavailable:
        controller.embedding.embed(["before"])
    assert unavailable.value.code is ErrorCode.MODEL_NOT_INSTALLED

    controller.activate(package_layout(tmp_path / "models"))

    assert controller.status == "READY"
    assert controller.embedding.embed(["文档"]).shape == (1, 2)
    assert controller.generation.complete("system", "user", 1) == host.base_url


def test_failed_replacement_keeps_previous_ready_runtime(tmp_path: Path) -> None:
    hosts = [FakeHost("READY", "http://old"), FakeHost("FAILED", "http://new")]
    controller = RuntimeModelController(
        tmp_path / "models",
        tmp_path / "logs",
        embedding_factory=lambda _: FakeEmbedding(),
        host_factory=lambda executable, model, logs: hosts.pop(0),
        generation_factory=lambda base_url: FakeGeneration(base_url),
    )
    packages = package_layout(tmp_path / "models")
    controller.activate(packages)

    with pytest.raises(RuntimeError, match="health"):
        controller.activate(packages)

    assert controller.status == "READY"
    assert controller.generation.complete("system", "user", 1) == "http://old"


def test_activation_rejects_package_paths_outside_model_root(tmp_path: Path) -> None:
    controller = RuntimeModelController(tmp_path / "models", tmp_path / "logs")
    external = tmp_path / "external"
    external.mkdir()

    with pytest.raises(ValueError, match="package root"):
        controller.activate(
            {
                "local-runtime": external,
                "local-embedding": external,
                "local-generation": external,
            }
        )


def test_existing_keyword_indexes_gain_vectors_after_embedding_activation(
    tmp_path: Path,
) -> None:
    knowledge_root = tmp_path / "indexes" / "kb-1"
    source = tmp_path / "note.txt"
    source.write_text("项目编号 XM-2026-001", encoding="utf-8")
    store = SqliteStore.open(knowledge_root / "knowledge.db")
    pipeline = IngestPipeline(store, FakeEmbedding(), knowledge_root / "vectors")
    pipeline.ingest(source, "kb-1", rebuild_index=False)
    store.close()

    rebuilt = rebuild_existing_indexes(tmp_path / "indexes", FakeEmbedding())

    assert rebuilt == 1
    assert (knowledge_root / "vectors" / "vectors.npy").is_file()
