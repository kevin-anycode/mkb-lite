from datetime import datetime
from pathlib import Path

from mkb_core.domain.models import FrozenModel


class KnowledgeBase(FrozenModel):
    id: str
    name: str
    color: str
    created_at: datetime
    document_count: int


class LibraryDocument(FrozenModel):
    id: str
    knowledge_base_id: str
    source_path: Path
    content_hash: str
    media_type: str
    size_bytes: int
    modified_ns: int
    status: str
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentSummary(FrozenModel):
    id: str
    knowledge_base_id: str
    filename: str
    # 原始文件的完整路径，界面用于展示和打开文件位置。
    path: str
    media_type: str
    size_bytes: int
    modified_ns: int
    status: str
    error_code: str | None = None
    error_message: str | None = None
    updated_at: datetime


class DocumentPage(FrozenModel):
    items: tuple[DocumentSummary, ...]
    total: int
    page: int
    page_size: int
