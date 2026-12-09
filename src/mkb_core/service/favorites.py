from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.service.database import ApplicationDatabase

FavoriteKind = Literal["answer", "source"]


class Favorite(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    kind: FavoriteKind
    target_id: str
    title: str
    content: str
    snapshot: dict[str, Any]
    created_at: datetime


class FavoritePage(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[Favorite, ...]
    total: int
    page: int
    page_size: int


class FavoriteService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database

    def add(
        self, kind: FavoriteKind, target_id: str, title: str,
        content: str, snapshot: dict[str, Any],
    ) -> Favorite:
        existing = self.find(kind, target_id)
        if existing is not None:
            return existing
        favorite_id = str(uuid4())
        self._database.execute(
            """INSERT INTO favorites(id, kind, target_id, title, content, snapshot_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (favorite_id, kind, target_id, title, content,
             json.dumps(snapshot, ensure_ascii=False), datetime.now(UTC).isoformat()),
        )
        return self.get(favorite_id)

    def get(self, favorite_id: str) -> Favorite:
        row = self._database.execute(
            "SELECT * FROM favorites WHERE id = ?", (favorite_id,)
        ).fetchone()
        if row is None:
            raise KeyError(favorite_id)
        return Favorite(
            id=str(row["id"]), kind=cast(FavoriteKind, str(row["kind"])),
            target_id=str(row["target_id"]), title=str(row["title"]),
            content=str(row["content"]), snapshot=json.loads(str(row["snapshot_json"])),
            created_at=datetime.fromisoformat(str(row["created_at"])),
        )

    def find(self, kind: FavoriteKind, target_id: str) -> Favorite | None:
        row = self._database.execute(
            "SELECT id FROM favorites WHERE kind = ? AND target_id = ?", (kind, target_id)
        ).fetchone()
        return None if row is None else self.get(str(row["id"]))

    def list(self, query: str = "", *, page: int = 1, page_size: int = 20) -> FavoritePage:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("invalid pagination")
        pattern = f"%{query.strip()}%"
        clause = "WHERE title LIKE ? OR content LIKE ?" if query.strip() else ""
        params: tuple[object, ...] = (pattern, pattern) if clause else ()
        total = self._database.execute(
            f"SELECT COUNT(*) AS count FROM favorites {clause}", params
        ).fetchone()
        assert total is not None  # COUNT(*) 恒返回一行
        rows = self._database.execute(
            f"SELECT id FROM favorites {clause} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (*params, page_size, (page - 1) * page_size),
        )
        return FavoritePage(
            items=tuple(self.get(str(row["id"])) for row in rows),
            total=int(total["count"]), page=page, page_size=page_size,
        )

    def remove(self, favorite_id: str) -> None:
        result = self._database.execute("DELETE FROM favorites WHERE id = ?", (favorite_id,))
        if result.rowcount == 0:
            raise KeyError(favorite_id)
