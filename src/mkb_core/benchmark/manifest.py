from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ManifestDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    knowledge_base_id: str


class ManifestQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    text: str
    category: Literal["exact", "semantic", "no_evidence", "citation"]
    expected_source: str | None = None


class CorpusManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1]
    documents: tuple[ManifestDocument, ...]
    queries: tuple[ManifestQuery, ...]

    @classmethod
    def load(cls, path: Path) -> "CorpusManifest":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

