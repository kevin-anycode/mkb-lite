from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.models import Locator
from mkb_core.service.database import ApplicationDatabase

MessageRole = Literal["user", "assistant"]
MessageStatus = Literal["COMPLETED", "REFUSED", "MODEL_UNAVAILABLE", "FAILED"]


class CitationSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)
    chunk_id: str
    document_id: str
    locators: tuple[Locator, ...]


class Conversation(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    title: str
    knowledge_base_ids: tuple[str, ...]
    created_at: datetime
    updated_at: datetime


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    conversation_id: str
    role: MessageRole
    content: str
    status: MessageStatus
    citations: tuple[CitationSnapshot, ...]
    engine: str | None = None
    created_at: datetime


class ConversationPage(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[Conversation, ...]
    total: int
    page: int
    page_size: int


class ConversationService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database

    def create(self, knowledge_base_ids: tuple[str, ...], title: str) -> Conversation:
        now = datetime.now(UTC)
        conversation = Conversation(
            id=str(uuid4()),
            title=title.strip()[:80] or "新对话",
            knowledge_base_ids=tuple(dict.fromkeys(knowledge_base_ids)),
            created_at=now,
            updated_at=now,
        )
        self._database.execute(
            """
            INSERT INTO conversations(
                id, title, knowledge_base_ids_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                conversation.id,
                conversation.title,
                json.dumps(conversation.knowledge_base_ids, ensure_ascii=False),
                now.isoformat(),
                now.isoformat(),
            ),
        )
        return conversation

    def get(self, conversation_id: str) -> Conversation:
        row = self._database.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if row is None:
            raise ValueError("conversation was not found")
        return Conversation(
            id=str(row["id"]),
            title=str(row["title"]),
            knowledge_base_ids=tuple(json.loads(str(row["knowledge_base_ids_json"]))),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    def add_message(
        self,
        conversation_id: str,
        role: MessageRole,
        content: str,
        status: MessageStatus,
        citations: tuple[CitationSnapshot, ...] = (),
        engine: str | None = None,
    ) -> Message:
        self.get(conversation_id)
        now = datetime.now(UTC)
        message = Message(
            id=str(uuid4()),
            conversation_id=conversation_id,
            role=role,
            content=content,
            status=status,
            citations=citations,
            engine=engine,
            created_at=now,
        )
        self._database.execute(
            """
            INSERT INTO messages(
                id, conversation_id, role, content, status, citations_json, engine, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message.id,
                message.conversation_id,
                message.role,
                message.content,
                message.status,
                json.dumps(
                    [citation.model_dump(mode="json") for citation in citations],
                    ensure_ascii=False,
                ),
                message.engine,
                now.isoformat(),
            ),
        )
        self._database.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now.isoformat(), conversation_id),
        )
        return message

    def list_messages(self, conversation_id: str) -> list[Message]:
        self.get(conversation_id)
        rows = self._database.execute(
            """
            SELECT * FROM messages
            WHERE conversation_id = ?
            ORDER BY created_at, id
            """,
            (conversation_id,),
        )
        return [
            Message(
                id=str(row["id"]),
                conversation_id=str(row["conversation_id"]),
                role=cast(MessageRole, str(row["role"])),
                content=str(row["content"]),
                status=cast(MessageStatus, str(row["status"])),
                citations=tuple(
                    CitationSnapshot.model_validate(item)
                    for item in json.loads(str(row["citations_json"]))
                ),
                engine=None if row["engine"] is None else str(row["engine"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
            )
            for row in rows
        ]

    def delete_conversation(self, conversation_id: str) -> None:
        self.get(conversation_id)
        self._database.execute(
            "DELETE FROM messages WHERE conversation_id = ?",
            (conversation_id,),
        )
        self._database.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )

    def get_message(self, message_id: str) -> Message:
        row = self._database.execute(
            "SELECT conversation_id FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        if row is None:
            raise ValueError("message was not found")
        return next(
            message for message in self.list_messages(str(row["conversation_id"]))
            if message.id == message_id
        )

    def list_conversations(
        self,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> ConversationPage:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("invalid pagination")
        total_row = self._database.execute(
            "SELECT COUNT(*) AS count FROM conversations"
        ).fetchone()
        assert total_row is not None  # COUNT(*) 恒返回一行
        rows = self._database.execute(
            """
            SELECT id FROM conversations
            ORDER BY updated_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (page_size, (page - 1) * page_size),
        )
        return ConversationPage(
            items=tuple(self.get(str(row["id"])) for row in rows),
            total=int(total_row["count"]),
            page=page,
            page_size=page_size,
        )
