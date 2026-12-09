import json
from pathlib import Path

import numpy as np

from mkb_core.benchmark.runner import BenchmarkRunner
from mkb_core.generation.answer import AnswerService


class _EvidenceEchoClient:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, timeout_s
        self.calls += 1
        payload = json.loads(user)
        if "天气" in payload["question"]:
            return json.dumps({"answer": "", "citations": []})
        return json.dumps(
            {
                "answer": "依据本地资料作答",
                "citations": [payload["evidence"][0]["chunk_id"]],
            }
        )


class _ConstantEmbedding:
    dimension = 2

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(texts), 1))


def test_runner_builds_index_and_writes_schema_valid_report(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "contract.txt").write_text("合同编号 HT-2026-021", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "documents": [{"path": "corpus/contract.txt", "knowledge_base_id": "work"}],
                "queries": [
                    {
                        "id": "exact-contract-number",
                        "text": "HT-2026-021",
                        "category": "exact",
                        "expected_source": "corpus/contract.txt",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    runner = BenchmarkRunner.for_hash_validation(tmp_path / "state")

    report = runner.run(manifest)
    report_path = tmp_path / "report.json"
    markdown_path = tmp_path / "report.md"
    report.write_json(report_path)
    report.write_markdown(markdown_path)

    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["environment"]["python_version"].startswith("3.12")
    assert payload["corpus"]["document_count"] == 1
    assert payload["metrics"]["top_10_hit_rate"] == 1.0
    assert "gates" in payload
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "| top_10_hit_rate | PASS |" in markdown
    assert "## Environment" in markdown


def test_runner_measures_grounded_answers_and_safe_refusals(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "policy.txt").write_text("报销申请需要在五个工作日内提交。", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "documents": [{"path": "corpus/policy.txt", "knowledge_base_id": "work"}],
                "queries": [
                    {
                        "id": "citation-policy",
                        "text": "报销申请多久提交",
                        "category": "citation",
                        "expected_source": "corpus/policy.txt",
                    },
                    {
                        "id": "missing-weather",
                        "text": "明天天气如何",
                        "category": "no_evidence",
                        "expected_source": None,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    client = _EvidenceEchoClient()
    runner = BenchmarkRunner(
        tmp_path / "state",
        embedding=_ConstantEmbedding(),
        answer_service=AnswerService(client),
    )

    report = runner.run(manifest)

    assert report.generation["citation_support_accuracy"] == 1.0
    assert report.generation["unsupported_answer_rate"] == 0.0
    assert report.gates["citation_support_accuracy"] is True
    assert report.gates["unsupported_answer_rate"] is True
    assert client.calls == 2


def test_runner_builds_generated_performance_corpus_without_changing_quality_labels(
    tmp_path: Path,
) -> None:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "source.txt").write_text("设备编号 DEV-001", encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "documents": [{"path": "corpus/source.txt", "knowledge_base_id": "work"}],
                "queries": [
                    {
                        "id": "exact-device",
                        "text": "DEV-001",
                        "category": "exact",
                        "expected_source": "corpus/source.txt",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    report = BenchmarkRunner.for_hash_validation(tmp_path / "state").run(
        manifest,
        performance_document_count=20,
    )

    assert report.corpus["document_count"] == 1
    assert report.corpus["performance_document_count"] == 20
    assert report.metrics.top_10_hit_rate == 1.0
    assert report.resources["index_time_seconds"] > 0
    assert report.resources["index_size_bytes"] > 0
