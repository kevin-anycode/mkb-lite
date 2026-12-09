from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
from fastembed import TextEmbedding
from numpy.typing import NDArray

from mkb_core.domain.errors import ErrorCode, MkbError


class FastEmbedProvider:
    def __init__(
        self,
        model_name: str,
        cache_dir: Path,
        *,
        allow_download: bool = False,
    ) -> None:
        self._cache_dir = cache_dir
        self._dimension = self._find_dimension(model_name)
        try:
            self._model = TextEmbedding(
                model_name=model_name,
                cache_dir=str(cache_dir),
                local_files_only=not allow_download,
            )
        except Exception as error:
            if allow_download:
                raise
            raise MkbError(
                ErrorCode.MODEL_NOT_INSTALLED,
                f"Embedding model is not installed: {model_name}",
            ) from error

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def cache_size_bytes(self) -> int:
        return sum(path.stat().st_size for path in self._cache_dir.rglob("*") if path.is_file())

    def embed(self, texts: Sequence[str]) -> NDArray[np.float32]:
        if not texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        vectors = np.vstack(
            [np.asarray(vector, dtype=np.float32) for vector in self._model.embed(texts)]
        )
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise ValueError("embedding model returned a zero vector")
        return np.asarray(vectors / norms, dtype=np.float32)

    @staticmethod
    def _find_dimension(model_name: str) -> int:
        model: dict[str, Any]
        for model in TextEmbedding.list_supported_models():
            if str(model.get("model", "")).casefold() == model_name.casefold():
                return int(model["dim"])
        raise ValueError(f"Unsupported FastEmbed model: {model_name}")

