import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from mkb_core.domain.errors import ErrorCode, MkbError


@dataclass(frozen=True)
class VectorHit:
    id: str
    score: float


class NumpyVectorIndex:
    def __init__(self, ids: tuple[str, ...], vectors: NDArray[np.float32]) -> None:
        self._ids = ids
        self._vectors = vectors

    @classmethod
    def build(
        cls,
        ids: Sequence[str],
        vectors: NDArray[np.generic],
    ) -> "NumpyVectorIndex":
        matrix = np.asarray(vectors, dtype=np.float32)
        if matrix.ndim != 2:
            raise ValueError("vectors must be a two-dimensional matrix")
        if len(ids) != matrix.shape[0]:
            raise ValueError("ID count does not match vector count")
        if len(set(ids)) != len(ids):
            raise ValueError("vector IDs must be unique")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise ValueError("vectors must not contain zero rows")
        normalized = np.asarray(matrix / norms, dtype=np.float32)
        return cls(tuple(ids), normalized)

    @classmethod
    def load(cls, directory: Path) -> "NumpyVectorIndex":
        ids_data = json.loads((directory / "ids.json").read_text(encoding="utf-8"))
        if not isinstance(ids_data, list) or not all(isinstance(item, str) for item in ids_data):
            raise ValueError("persisted vector IDs are invalid")
        vectors = np.load(directory / "vectors.npy", allow_pickle=False)
        return cls.build(ids_data, vectors)

    @property
    def dimension(self) -> int:
        return int(self._vectors.shape[1])

    def save(self, directory: Path) -> None:
        directory.parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=f".{directory.name}-", dir=directory.parent))
        backup = directory.with_name(f".{directory.name}-backup")
        try:
            (temporary / "ids.json").write_text(
                json.dumps(self._ids, ensure_ascii=False), encoding="utf-8"
            )
            np.save(temporary / "vectors.npy", self._vectors, allow_pickle=False)
            if backup.exists():
                shutil.rmtree(backup)
            if directory.exists():
                os.replace(directory, backup)
            os.replace(temporary, directory)
            if backup.exists():
                shutil.rmtree(backup)
        except Exception:
            if not directory.exists() and backup.exists():
                os.replace(backup, directory)
            raise
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)

    def search(self, vector: NDArray[np.generic], limit: int) -> list[VectorHit]:
        query = np.asarray(vector, dtype=np.float32)
        if query.ndim != 1 or query.shape[0] != self.dimension:
            raise MkbError(
                ErrorCode.VECTOR_DIMENSION_MISMATCH,
                f"Expected vector dimension {self.dimension}, received {query.shape}",
            )
        if limit <= 0:
            return []
        norm = float(np.linalg.norm(query))
        if norm == 0:
            raise ValueError("query vector must not be zero")
        scores = self._vectors @ (query / norm)
        order = np.argsort(-scores, kind="stable")[:limit]
        return [VectorHit(id=self._ids[int(index)], score=float(scores[index])) for index in order]

    def remove(self, chunk_ids: Sequence[str]) -> None:
        removed = set(chunk_ids)
        if not removed:
            return
        keep = [index for index, chunk_id in enumerate(self._ids) if chunk_id not in removed]
        self._ids = tuple(self._ids[index] for index in keep)
        if keep:
            rows = self._vectors[np.array(keep, dtype=np.intp)]
            self._vectors = np.asarray(rows, dtype=np.float32)
        else:
            self._vectors = np.zeros((0, self.dimension), dtype=np.float32)
