from pathlib import Path

import numpy as np
import pytest

from mkb_core.embedding.fastembed import FastEmbedProvider


@pytest.mark.external_model
def test_chinese_embedding_similarity_smoke() -> None:
    cache_dir = Path("artifacts/models/embeddings")
    provider = FastEmbedProvider(
        model_name="BAAI/bge-small-zh-v1.5",
        cache_dir=cache_dir,
        allow_download=True,
    )

    vectors = provider.embed(["延期交付", "供应方发生延期交付", "今天天气晴朗"])

    assert vectors.shape == (3, 512)
    assert float(np.dot(vectors[0], vectors[1])) > float(np.dot(vectors[0], vectors[2]))
    assert provider.cache_size_bytes > 0
