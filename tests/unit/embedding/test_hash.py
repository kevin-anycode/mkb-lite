import numpy as np

from mkb_core.embedding.hash import HashEmbeddingProvider


def test_hash_embeddings_are_normalized_and_repeatable() -> None:
    provider = HashEmbeddingProvider(dimension=64)

    first = provider.embed(["延期交付"])
    second = provider.embed(["延期交付"])

    np.testing.assert_allclose(first, second)
    np.testing.assert_allclose(np.linalg.norm(first, axis=1), [1.0], atol=1e-6)
    assert first.dtype == np.float32


def test_hash_embeddings_preserve_requested_batch_shape() -> None:
    provider = HashEmbeddingProvider(dimension=32)

    assert provider.embed([]).shape == (0, 32)
    assert provider.embed(["一", "二"]).shape == (2, 32)

