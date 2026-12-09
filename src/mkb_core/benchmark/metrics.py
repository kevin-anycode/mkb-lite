from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict


class QueryObservation(BaseModel):
    model_config = ConfigDict(frozen=True)
    query_id: str
    category: Literal["exact", "semantic", "no_evidence", "citation"]
    expected_document_id: str | None
    ranks: tuple[str, ...]
    latency_ms: float


class RetrievalMetrics(BaseModel):
    model_config = ConfigDict(frozen=True)
    top_10_hit_rate: float
    exact_success_rate: float
    p50_latency_ms: float
    p95_latency_ms: float


def calculate_metrics(observations: list[QueryObservation]) -> RetrievalMetrics:
    labeled = [item for item in observations if item.expected_document_id is not None]
    exact = [item for item in labeled if item.category == "exact"]
    hit_count = sum(item.expected_document_id in item.ranks[:10] for item in labeled)
    exact_count = sum(item.expected_document_id in item.ranks[:10] for item in exact)
    latencies = np.asarray([item.latency_ms for item in observations], dtype=np.float64)
    return RetrievalMetrics(
        top_10_hit_rate=hit_count / len(labeled) if labeled else 0.0,
        exact_success_rate=exact_count / len(exact) if exact else 0.0,
        p50_latency_ms=float(np.percentile(latencies, 50)) if len(latencies) else 0.0,
        p95_latency_ms=float(np.percentile(latencies, 95)) if len(latencies) else 0.0,
    )

