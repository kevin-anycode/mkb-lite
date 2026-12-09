import hashlib
import time
from pathlib import Path

import numpy as np
import psutil

from mkb_core.benchmark.environment import capture_environment
from mkb_core.benchmark.manifest import CorpusManifest
from mkb_core.benchmark.metrics import QueryObservation, calculate_metrics
from mkb_core.benchmark.report import BenchmarkReport
from mkb_core.domain.models import Chunk, Locator, SourceDocument
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.generation.answer import AnswerService
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.retrieval.hybrid import HybridRetriever
from mkb_core.storage.sqlite_store import SqliteStore
from mkb_core.vector.numpy_index import NumpyVectorIndex


class BenchmarkRunner:
    def __init__(
        self,
        state_directory: Path,
        *,
        embedding: EmbeddingProvider | None = None,
        answer_service: AnswerService | None = None,
    ) -> None:
        self._state_directory = state_directory
        self._embedding = embedding
        self._answer_service = answer_service

    @classmethod
    def for_hash_validation(cls, state_directory: Path) -> "BenchmarkRunner":
        return cls(state_directory)

    def run(
        self,
        manifest_path: Path,
        *,
        performance_document_count: int | None = None,
    ) -> BenchmarkReport:
        manifest = CorpusManifest.load(manifest_path)
        base = manifest_path.parent
        self._state_directory.mkdir(parents=True, exist_ok=True)
        store = SqliteStore.open(self._state_directory / "knowledge.db")
        embedding = self._embedding or HashEmbeddingProvider(dimension=64)
        pipeline = IngestPipeline(store, embedding, self._state_directory / "vectors")
        source_ids: dict[str, str] = {}
        citation_attempts = 0
        supported_citations = 0
        no_evidence_attempts = 0
        unsupported_answers = 0
        process = psutil.Process()
        peak_rss = process.memory_info().rss
        try:
            for item in manifest.documents:
                source_path = (base / item.path).resolve()
                result = pipeline.ingest(source_path, item.knowledge_base_id)
                source_ids[item.path] = result.document.id
            retriever = HybridRetriever(store, embedding, pipeline.load_vector_index())
            observations: list[QueryObservation] = []
            for query in manifest.queries:
                started = time.perf_counter()
                hits = retriever.search(query.text, limit=10)
                latency_ms = (time.perf_counter() - started) * 1000
                expected_id = (
                    source_ids.get(query.expected_source)
                    if query.expected_source is not None
                    else None
                )
                observations.append(
                    QueryObservation(
                        query_id=query.id,
                        category=query.category,
                        expected_document_id=expected_id,
                        ranks=tuple(hit.document_id for hit in hits),
                        latency_ms=latency_ms,
                    )
                )
                if self._answer_service is not None and query.category == "citation":
                    citation_attempts += 1
                    answer = self._answer_service.answer(query.text, hits[:3])
                    expected_document_id = expected_id
                    if answer.grounded and expected_document_id is not None and any(
                        citation.document_id == expected_document_id
                        for citation in answer.citations
                    ):
                        supported_citations += 1
                elif self._answer_service is not None and query.category == "no_evidence":
                    no_evidence_attempts += 1
                    answer = self._answer_service.answer(query.text, hits[:3])
                    if answer.grounded:
                        unsupported_answers += 1
                peak_rss = max(peak_rss, process.memory_info().rss)
            metrics = calculate_metrics(observations)
            measured_document_count = len(manifest.documents)
            index_time_seconds = 0.0
            if (
                performance_document_count is not None
                and performance_document_count > measured_document_count
            ):
                index_started = time.perf_counter()
                self._add_performance_documents(
                    store,
                    performance_document_count - measured_document_count,
                )
                chunks = store.all_chunks()
                vectors = embedding.embed([chunk.text for chunk in chunks])
                NumpyVectorIndex.build([chunk.id for chunk in chunks], vectors).save(
                    self._state_directory / "vectors"
                )
                index_time_seconds = time.perf_counter() - index_started
                performance_retriever = HybridRetriever(
                    store,
                    embedding,
                    pipeline.load_vector_index(),
                )
                for query in manifest.queries:
                    performance_retriever.search(query.text, limit=10)
                performance_latencies = []
                for query in manifest.queries:
                    started = time.perf_counter()
                    performance_retriever.search(query.text, limit=10)
                    performance_latencies.append((time.perf_counter() - started) * 1000)
                metrics = metrics.model_copy(
                    update={
                        "p50_latency_ms": float(np.percentile(performance_latencies, 50)),
                        "p95_latency_ms": float(np.percentile(performance_latencies, 95)),
                    }
                )
                measured_document_count = performance_document_count
                peak_rss = max(peak_rss, process.memory_info().rss)
        finally:
            store.close()

        citation_accuracy = (
            supported_citations / citation_attempts if citation_attempts else 0.0
        )
        unsupported_rate = (
            unsupported_answers / no_evidence_attempts if no_evidence_attempts else 0.0
        )
        generation_measured = self._answer_service is not None

        return BenchmarkReport(
            schema_version=1,
            environment=capture_environment(self._state_directory),
            corpus={
                "document_count": len(manifest.documents),
                "query_count": len(manifest.queries),
                "performance_document_count": measured_document_count,
            },
            observations=tuple(observations),
            metrics=metrics,
            gates={
                "top_10_hit_rate": metrics.top_10_hit_rate >= 0.90,
                "exact_success_rate": metrics.exact_success_rate >= 0.98,
                "warm_search_p95": metrics.p95_latency_ms <= 2000,
                "citation_support_accuracy": (
                    citation_accuracy >= 0.90 if generation_measured else None
                ),
                "unsupported_answer_rate": (
                    unsupported_rate <= 0.05 if generation_measured else None
                ),
            },
            generation={
                "citation_attempts": citation_attempts,
                "citation_support_accuracy": citation_accuracy,
                "no_evidence_attempts": no_evidence_attempts,
                "unsupported_answer_rate": unsupported_rate,
            },
            resources={
                "peak_rss_bytes": peak_rss,
                "index_time_seconds": index_time_seconds,
                "index_size_bytes": self._directory_size(self._state_directory),
            },
        )

    def _add_performance_documents(self, store: SqliteStore, count: int) -> None:
        for index in range(count):
            digest = hashlib.sha256(f"performance-document-{index}".encode()).hexdigest()
            document_id = f"perf-{digest[:24]}"
            text = f"性能基准占位文档 {index}，仅用于测量大文档库的本地检索延迟。"
            document = SourceDocument(
                id=document_id,
                path=self._state_directory / "generated" / f"perf-{index}.txt",
                content_hash=digest,
                size_bytes=len(text.encode("utf-8")),
                modified_ns=index,
                media_type="text/plain",
            )
            chunk = Chunk(
                id=f"{document_id}-chunk-0",
                document_id=document_id,
                ordinal=0,
                text=text,
                locators=(Locator(kind="line", value="1"),),
                metadata={"knowledge_base_id": "performance"},
            )
            store.replace_document(document, (chunk,))

    @staticmethod
    def _directory_size(path: Path) -> int:
        return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
