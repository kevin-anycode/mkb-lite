import json
from pathlib import Path

import numpy as np
import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.vector.numpy_index import NumpyVectorIndex


def test_vector_index_round_trip(tmp_path: Path) -> None:
    index = NumpyVectorIndex.build(["a", "b"], np.eye(2, dtype=np.float32))
    index.save(tmp_path / "index")

    loaded = NumpyVectorIndex.load(tmp_path / "index")

    hit = loaded.search(np.array([0.9, 0.1], dtype=np.float32), 1)[0]
    assert hit.id == "a"
    assert hit.score == pytest.approx(0.9938837)


def test_vector_index_rejects_query_with_wrong_dimension() -> None:
    index = NumpyVectorIndex.build(["a", "b"], np.eye(2, dtype=np.float32))

    with pytest.raises(MkbError) as error:
        index.search(np.ones(3, dtype=np.float32), 1)

    assert error.value.code is ErrorCode.VECTOR_DIMENSION_MISMATCH


def test_vector_index_rejects_corrupt_persisted_id_count(tmp_path: Path) -> None:
    directory = tmp_path / "index"
    NumpyVectorIndex.build(["a", "b"], np.eye(2, dtype=np.float32)).save(directory)
    (directory / "ids.json").write_text(json.dumps(["a"]), encoding="utf-8")

    with pytest.raises(ValueError, match="ID count does not match"):
        NumpyVectorIndex.load(directory)

