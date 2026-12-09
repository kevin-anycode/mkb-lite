from __future__ import annotations

import json
import sys
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.embedding.fastembed import FastEmbedProvider
from mkb_core.generation.client import GenerationClient, LlamaServerClient
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.runtime.model_host import ModelHost
from mkb_core.storage.sqlite_store import SqliteStore


class RuntimeHost(Protocol):
    @property
    def base_url(self) -> str | None: ...

    def start(self) -> str: ...

    def stop(self) -> None: ...


class _UnavailableEmbedding:
    @property
    def dimension(self) -> int:
        return 512

    def embed(self, texts: Sequence[str]) -> NDArray[np.float32]:
        del texts
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "Embedding model is unavailable.")


class _UnavailableGeneration:
    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, user, timeout_s
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "Generation model is unavailable.")


class ManagedEmbeddingProvider:
    def __init__(self) -> None:
        self._delegate: EmbeddingProvider = _UnavailableEmbedding()
        self._lock = threading.RLock()

    @property
    def dimension(self) -> int:
        with self._lock:
            return self._delegate.dimension

    def embed(self, texts: Sequence[str]) -> NDArray[np.float32]:
        with self._lock:
            delegate = self._delegate
        return delegate.embed(texts)

    def replace(self, delegate: EmbeddingProvider) -> None:
        with self._lock:
            self._delegate = delegate


class ManagedGenerationClient:
    def __init__(self) -> None:
        self._delegate: GenerationClient = _UnavailableGeneration()
        self._lock = threading.RLock()

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        with self._lock:
            delegate = self._delegate
        return delegate.complete(system, user, timeout_s)

    def replace(self, delegate: GenerationClient) -> None:
        with self._lock:
            self._delegate = delegate


EmbeddingFactory = Callable[[Path], EmbeddingProvider]
HostFactory = Callable[[Path, Path, Path], RuntimeHost]
GenerationFactory = Callable[[str], GenerationClient]


def _runtime_executable(runtime_package: Path) -> Path:
    """运行组件里的 llama-server 可执行文件，按平台取名。

    Windows 解包后是平铺的 llama-server.exe；macOS 官方 tar.gz 解包常带
    顶层目录，root 下找不到就整包递归找（take sorted 第一个，保证确定性）。
    """
    binary = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    candidate = runtime_package / binary
    if candidate.is_file():
        return candidate
    matches = sorted(runtime_package.glob(f"**/{binary}"))
    return matches[0] if matches else candidate


def _embedding_factory(package: Path) -> EmbeddingProvider:
    return FastEmbedProvider("BAAI/bge-small-zh-v1.5", package, allow_download=False)


def _host_factory(executable: Path, model: Path, logs: Path) -> RuntimeHost:
    return ModelHost(
        executable=executable,
        model_path=model,
        logs_directory=logs,
        extra_arguments=("--ctx-size", "4096", "--parallel", "1", "--jinja"),
    )


def _generation_factory(base_url: str) -> GenerationClient:
    return LlamaServerClient(base_url, "qwen3-4b-instruct-2507")


def rebuild_existing_indexes(indexes_root: Path, embedding: EmbeddingProvider) -> int:
    rebuilt = 0
    if not indexes_root.is_dir():
        return rebuilt
    for knowledge_root in sorted(path for path in indexes_root.iterdir() if path.is_dir()):
        database_path = knowledge_root / "knowledge.db"
        if not database_path.is_file():
            continue
        store = SqliteStore.open(database_path)
        try:
            if not store.all_chunks():
                continue
            IngestPipeline(store, embedding, knowledge_root / "vectors").rebuild_index()
            rebuilt += 1
        finally:
            store.close()
    return rebuilt


class RuntimeModelController:
    def __init__(
        self,
        models_root: Path,
        logs_directory: Path,
        *,
        embedding_factory: EmbeddingFactory = _embedding_factory,
        host_factory: HostFactory = _host_factory,
        generation_factory: GenerationFactory = _generation_factory,
    ) -> None:
        self._models_root = models_root.resolve()
        self._packages_root = self._models_root / "packages"
        self._logs_directory = logs_directory
        self._embedding_factory = embedding_factory
        self._host_factory = host_factory
        self._generation_factory = generation_factory
        self._host: RuntimeHost | None = None
        self._status = "UNAVAILABLE"
        self._lock = threading.RLock()
        self.embedding = ManagedEmbeddingProvider()
        self.generation = ManagedGenerationClient()

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    def activate(self, packages: dict[str, Path]) -> None:
        required = {"local-runtime", "local-embedding", "local-generation"}
        if set(packages) != required:
            raise ValueError("active package set is incomplete")
        resolved = {name: self._validate_package(path) for name, path in packages.items()}
        executable = _runtime_executable(resolved["local-runtime"])
        model = resolved["local-generation"] / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
        embedding_root = resolved["local-embedding"]
        if not executable.is_file() or not model.is_file():
            raise ValueError("active package is missing a required runtime file")

        new_host: RuntimeHost | None = None
        try:
            new_embedding = self._embedding_factory(embedding_root)
            new_host = self._host_factory(executable, model, self._logs_directory)
            if new_host.start() != "READY" or new_host.base_url is None:
                raise RuntimeError("local model health check failed")
            new_generation = self._generation_factory(new_host.base_url)
        except Exception:
            if new_host is not None:
                new_host.stop()
            with self._lock:
                if self._host is None:
                    self._status = "FAILED"
            raise

        with self._lock:
            previous_host = self._host
            self.embedding.replace(new_embedding)
            self.generation.replace(new_generation)
            self._host = new_host
            self._status = "READY"
        if previous_host is not None:
            previous_host.stop()

    def activate_from_disk(self) -> bool:
        active_path = self._models_root / "active.json"
        if not active_path.is_file():
            return False
        payload = json.loads(active_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in payload.items()
        ):
            raise ValueError("active model manifest is invalid")
        packages = {
            component_id: self._packages_root / component_id / version
            for component_id, version in payload.items()
        }
        self.activate(packages)
        return True

    def deactivate(self) -> None:
        with self._lock:
            previous_host = self._host
            self._host = None
            self.embedding.replace(_UnavailableEmbedding())
            self.generation.replace(_UnavailableGeneration())
            self._status = "UNAVAILABLE"
        if previous_host is not None:
            previous_host.stop()

    def _validate_package(self, path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(self._packages_root):
            raise ValueError("model path is outside the package root")
        if not resolved.is_dir():
            raise ValueError("active package directory is missing")
        return resolved
