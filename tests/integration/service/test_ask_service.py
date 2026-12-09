import json
from collections.abc import Sequence
from pathlib import Path

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import Locator
from mkb_core.domain.search import SearchHit
from mkb_core.generation.answer import AnswerService
from mkb_core.service.ask import AskService
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase


class StaticEvidence:
    def __init__(self, hits: Sequence[SearchHit]) -> None:
        self.hits = tuple(hits)
        self.requested_limit: int | None = None

    def retrieve_evidence(
        self,
        question: str,
        knowledge_base_ids: tuple[str, ...],
        *,
        limit: int,
    ) -> tuple[SearchHit, ...]:
        del question, knowledge_base_ids
        self.requested_limit = limit
        return self.hits[:limit]


class CitingClient:
    def __init__(self, cited_chunk_id: str = "chunk-1") -> None:
        self.cited_chunk_id = cited_chunk_id
        self.calls = 0
        self.evidence_count = 0

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, timeout_s
        self.calls += 1
        payload = json.loads(user)
        self.evidence_count = len(payload["evidence"])
        return json.dumps(
            {"answer": "延期交付违约金为 5%。", "citations": [self.cited_chunk_id]},
            ensure_ascii=False,
        )


class MissingModelClient:
    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, user, timeout_s
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "private model path")


def hit(
    chunk_id: str = "chunk-1",
    *,
    semantic_score: float | None = 0.9,
    match_kind: str = "related",
) -> SearchHit:
    return SearchHit(
        chunk_id=chunk_id,
        document_id="document-1",
        text="合同约定延期交付违约金为 5%。",
        locators=(Locator(kind="line", value="1"),),
        score=0.8,
        match_kind=match_kind,
        semantic_score=semantic_score,
    )


def services(
    tmp_path: Path,
    evidence: StaticEvidence,
    client: CitingClient | MissingModelClient,
) -> tuple[ApplicationDatabase, ConversationService, AskService]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(conversations, evidence, AnswerService(client))
    return database, conversations, ask


def test_low_confidence_evidence_refuses_without_calling_model(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(semantic_score=0.2),))
    client = CitingClient()
    database, conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "REFUSED"
        assert "没找到答案" in result.answer
        assert "不凭空编造" in result.answer
        assert client.calls == 0
        roles = [
            message.role
            for message in conversations.list_messages(result.conversation_id)
        ]
        assert roles == [
            "user",
            "assistant",
        ]
    finally:
        database.close()


def test_unknown_citation_becomes_persisted_refusal(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(),))
    client = CitingClient("invented-chunk")
    database, conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "REFUSED"
        assert result.citations == ()
        assert conversations.list_messages(result.conversation_id)[-1].status == "REFUSED"
    finally:
        database.close()


def test_model_unavailable_keeps_user_question_and_hides_technical_error(
    tmp_path: Path,
) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database, conversations, ask = services(tmp_path, evidence, MissingModelClient())
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))
        messages = conversations.list_messages(result.conversation_id)

        assert result.status == "MODEL_UNAVAILABLE"
        assert result.answer == "本地问答模型暂时不可用，你仍可继续搜索和查看原文。"
        assert messages[0].content == "违约金是多少？"
        assert "private model path" not in messages[-1].content
    finally:
        database.close()


def test_greeting_gets_friendly_reply_without_model(tmp_path: Path) -> None:
    evidence = StaticEvidence(())
    client = CitingClient()
    database, conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("你好", ("kb-1",))

        assert result.status == "COMPLETED"
        assert result.citations == ()
        assert "很高兴见到你" in result.answer
        assert client.calls == 0
        statuses = [
            message.status
            for message in conversations.list_messages(result.conversation_id)
        ]
        assert statuses == ["COMPLETED", "COMPLETED"]
    finally:
        database.close()


def test_identity_question_introduces_capabilities(tmp_path: Path) -> None:
    evidence = StaticEvidence(())
    client = CitingClient()
    database, _conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("你能做什么？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert "资料不出本机" in result.answer
        assert client.calls == 0
    finally:
        database.close()


def test_greeting_embedded_in_real_question_still_uses_evidence(
    tmp_path: Path,
) -> None:
    evidence = StaticEvidence((hit(),))
    client = CitingClient()
    database, _conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("你好，违约金是多少？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert "违约金为 5%" in result.answer
        assert client.calls == 1
    finally:
        database.close()


def test_completed_answer_uses_three_chunks_and_preserves_citation_snapshot(
    tmp_path: Path,
) -> None:
    evidence = StaticEvidence(tuple(hit(f"chunk-{number}") for number in range(1, 5)))
    client = CitingClient()
    database, conversations, ask = services(tmp_path, evidence, client)
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))
        before = conversations.list_messages(result.conversation_id)[-1]

        database.execute("DELETE FROM library_documents")
        after = conversations.list_messages(result.conversation_id)[-1]

        assert result.status == "COMPLETED"
        assert result.message_id == before.id
        assert evidence.requested_limit == 3
        assert client.evidence_count == 3
        assert before.citations[0].chunk_id == "chunk-1"
        assert after.citations == before.citations
        assert after.citations[0].locators[0].value == "1"
    finally:
        database.close()


def test_local_fallback_notice_carries_cloud_error_reason(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(
        conversations,
        evidence,
        AnswerService(CitingClient()),
        engine_provider=lambda: "local",
        cloud_error_provider=lambda: "云端模型调用超出限频，请稍后再试。",
    )
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert result.engine == "local"
        assert result.notice == "云端模型调用超出限频，请稍后再试。本次回答由本机模型完成。"
    finally:
        database.close()


def test_cloud_success_has_no_notice(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(
        conversations,
        evidence,
        AnswerService(CitingClient()),
        engine_provider=lambda: "cloud",
        cloud_error_provider=lambda: None,
    )
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert result.notice is None
    finally:
        database.close()


def test_failed_ask_surfaces_cloud_error_notice(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(
        conversations,
        evidence,
        AnswerService(MissingModelClient()),
        cloud_error_provider=lambda: "云端模型调用超出限频，请稍后再试。",
    )
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "MODEL_UNAVAILABLE"
        assert result.notice == "云端模型调用超出限频，请稍后再试。"
    finally:
        database.close()


class MessyJsonClient:
    """云端模型风格：JSON 前后有说明文字，还附带多余字段。"""

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, timeout_s
        return (
            "好的，以下是回答：\n```json\n"
            '{"answer": "延期交付违约金为 5%。", "citations": ["chunk-1"], "confidence": 0.9}\n'
            "```\n以上内容供参考。"
        )


def test_cloud_style_messy_json_still_grounded(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(conversations, evidence, AnswerService(MessyJsonClient()))
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert "违约金为 5%" in result.answer
        assert result.citations[0].chunk_id == "chunk-1"
    finally:
        database.close()


def test_refused_ask_carries_model_output_notice(tmp_path: Path) -> None:
    class NonJsonClient:
        def complete(self, system: str, user: str, timeout_s: float) -> str:
            del system, user, timeout_s
            return "这个问题我无法回答。"

    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(conversations, evidence, AnswerService(NonJsonClient()))
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "REFUSED"
        assert result.notice is not None
        assert "格式" in result.notice
    finally:
        database.close()


class ThinkingJsonClient:
    """推理型模型：先把思考过程写进正文，再给出 JSON。"""

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, timeout_s
        return (
            "<think>用户问违约金，证据里写了 5%。</think>\n"
            '{"answer": "延期交付违约金为 5%。", "citations": ["chunk-1"]}'
        )


def test_thinking_model_output_still_grounded(tmp_path: Path) -> None:
    evidence = StaticEvidence((hit(match_kind="exact"),))
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    ask = AskService(conversations, evidence, AnswerService(ThinkingJsonClient()))
    try:
        result = ask.ask("违约金是多少？", ("kb-1",))

        assert result.status == "COMPLETED"
        assert "违约金为 5%" in result.answer
        assert result.citations[0].chunk_id == "chunk-1"
    finally:
        database.close()
