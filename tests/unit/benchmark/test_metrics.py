import pytest

from mkb_core.benchmark.metrics import QueryObservation, calculate_metrics


def test_metrics_use_literal_expected_values() -> None:
    observations = [
        QueryObservation(
            query_id="q1",
            category="exact",
            expected_document_id="d1",
            ranks=("d1", "d2"),
            latency_ms=10,
        ),
        QueryObservation(
            query_id="q2",
            category="semantic",
            expected_document_id="d3",
            ranks=("d2", "d3"),
            latency_ms=20,
        ),
        QueryObservation(
            query_id="q3",
            category="exact",
            expected_document_id="missing",
            ranks=("d1",),
            latency_ms=30,
        ),
    ]

    metrics = calculate_metrics(observations)

    assert metrics.top_10_hit_rate == pytest.approx(2 / 3)
    assert metrics.exact_success_rate == pytest.approx(1 / 2)
    assert metrics.p50_latency_ms == 20
    assert metrics.p95_latency_ms == pytest.approx(29)

