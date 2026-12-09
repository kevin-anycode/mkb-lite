from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.search import SearchHit
from mkb_core.generation.answer import AnswerService
from mkb_core.service.conversations import (
    CitationSnapshot,
    ConversationService,
    MessageStatus,
)
from mkb_core.service.smalltalk import smalltalk_reply

_LOGGER = logging.getLogger(__name__)
_MODEL_UNAVAILABLE_MESSAGE = "本地问答模型暂时不可用，你仍可继续搜索和查看原文。"
_FAILED_MESSAGE = "暂时无法完成问答，请稍后重试；你仍可继续搜索和查看原文。"
# 云端模型拒答时给用户解释原因，而不是只显示笼统的拒答文案。
_REFUSAL_NOTICES = {
    "INVALID_MODEL_OUTPUT": (
        "本次云端模型返回的内容没能解析出带引用的结果（模型输出格式偶发偏差），重试通常可解决。"
    ),
    "UNKNOWN_CITATION": "本次云端模型给出的引用和证据对不上，为避免编造内容已拒绝回答。",
}


class EvidenceProvider(Protocol):
    def retrieve_evidence(
        self,
        question: str,
        knowledge_base_ids: tuple[str, ...],
        *,
        limit: int,
    ) -> Sequence[SearchHit]: ...


class AskResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    conversation_id: str
    message_id: str | None = None
    answer: str
    status: MessageStatus
    citations: tuple[CitationSnapshot, ...]
    engine: str | None = None
    # 云端失败原因等补充说明，界面显示在回答下方；无提示时为 None。
    notice: str | None = None


class AskService:
    def __init__(
        self,
        conversations: ConversationService,
        evidence: EvidenceProvider,
        answers: AnswerService,
        engine_provider: Callable[[], str] | None = None,
        cloud_error_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self._conversations = conversations
        self._evidence = evidence
        self._answers = answers
        self._engine_provider = engine_provider
        self._cloud_error_provider = cloud_error_provider

    def ask(
        self,
        question: str,
        knowledge_base_ids: tuple[str, ...],
        conversation_id: str | None = None,
    ) -> AskResult:
        normalized_question = question.strip()
        if not normalized_question:
            raise ValueError("question must not be blank")
        if conversation_id is None:
            conversation = self._conversations.create(
                knowledge_base_ids,
                normalized_question,
            )
            conversation_id = conversation.id
        else:
            self._conversations.get(conversation_id)
        self._conversations.add_message(
            conversation_id,
            "user",
            normalized_question,
            "COMPLETED",
        )

        smalltalk = smalltalk_reply(normalized_question)
        if smalltalk is not None:
            saved = self._conversations.add_message(
                conversation_id,
                "assistant",
                smalltalk,
                "COMPLETED",
            )
            return AskResult(
                conversation_id=conversation_id,
                message_id=saved.id,
                answer=smalltalk,
                status="COMPLETED",
                citations=(),
            )

        evidence = tuple(
            self._evidence.retrieve_evidence(
                normalized_question,
                knowledge_base_ids,
                limit=3,
            )
        )[:3]
        try:
            answer = self._answers.answer(normalized_question, evidence)
        except MkbError as error:
            if error.code is ErrorCode.MODEL_NOT_INSTALLED:
                return self._persist_failure(
                    conversation_id,
                    "MODEL_UNAVAILABLE",
                    _MODEL_UNAVAILABLE_MESSAGE,
                    error,
                )
            return self._persist_failure(conversation_id, "FAILED", _FAILED_MESSAGE, error)
        except Exception as error:
            return self._persist_failure(conversation_id, "FAILED", _FAILED_MESSAGE, error)

        status: MessageStatus = "COMPLETED" if answer.grounded else "REFUSED"
        engine = self._engine_provider() if self._engine_provider else None
        cloud_error = self._cloud_error_provider() if self._cloud_error_provider else None
        # 本机回落且云端确实尝试过并失败时，把原因告诉用户，而不是静默降级。
        notice = (
            f"{cloud_error}本次回答由本机模型完成。"
            if engine == "local" and cloud_error
            else None
        )
        if status == "REFUSED" and answer.refusal_reason:
            refusal_notice = _REFUSAL_NOTICES.get(answer.refusal_reason)
            notice = refusal_notice if refusal_notice else notice
        citations = tuple(
            CitationSnapshot(
                chunk_id=citation.chunk_id,
                document_id=citation.document_id,
                locators=citation.locators,
            )
            for citation in answer.citations
        )
        saved = self._conversations.add_message(
            conversation_id,
            "assistant",
            answer.text,
            status,
            citations,
            engine=engine,
        )
        return AskResult(
            conversation_id=conversation_id,
            message_id=saved.id,
            answer=answer.text,
            status=status,
            citations=citations,
            engine=engine,
            notice=notice,
        )

    def _persist_failure(
        self,
        conversation_id: str,
        status: MessageStatus,
        message: str,
        error: Exception,
    ) -> AskResult:
        _LOGGER.exception("Local answer generation failed", exc_info=error)
        cloud_error = self._cloud_error_provider() if self._cloud_error_provider else None
        notice = cloud_error or None
        saved = self._conversations.add_message(
            conversation_id,
            "assistant",
            message,
            status,
        )
        return AskResult(
            conversation_id=conversation_id,
            message_id=saved.id,
            answer=message,
            status=status,
            citations=(),
            engine="local",
            notice=notice,
        )
