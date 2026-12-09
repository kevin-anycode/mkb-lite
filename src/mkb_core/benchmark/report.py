import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mkb_core.benchmark.metrics import QueryObservation, RetrievalMetrics


class BenchmarkReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    schema_version: int
    environment: dict[str, Any]
    corpus: dict[str, int]
    observations: tuple[QueryObservation, ...]
    metrics: RetrievalMetrics
    gates: dict[str, bool | None]
    generation: dict[str, float | int] = Field(default_factory=dict)
    resources: dict[str, float | int] = Field(default_factory=dict)
    model: dict[str, str | int] = Field(default_factory=dict)

    def write_json(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def write_markdown(self, path: Path) -> None:
        """Write a human-readable companion without exposing local paths."""

        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# MKB Technical Validation Report",
            "",
            "## Release gates",
            "",
            "| Gate | Result |",
            "|---|---|",
        ]
        for name, result in self.gates.items():
            status = "NOT MEASURED" if result is None else ("PASS" if result else "FAIL")
            lines.append(f"| {name} | {status} |")
        lines.extend(
            [
                "",
                "## Retrieval metrics",
                "",
                f"- Top-10 hit rate: {self.metrics.top_10_hit_rate:.2%}",
                f"- Exact-field success: {self.metrics.exact_success_rate:.2%}",
                f"- Warm search P95: {self.metrics.p95_latency_ms:.2f} ms",
                "",
                "## Environment",
                "",
            ]
        )
        lines.extend(f"- {key}: {value}" for key, value in self.environment.items())
        lines.extend(["", "## Model", ""])
        lines.extend(f"- {key}: {value}" for key, value in self.model.items())
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

