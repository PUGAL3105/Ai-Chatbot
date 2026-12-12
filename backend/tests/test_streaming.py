import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import litellm
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AIServiceUnavailableError
from app.db.models import AuditEvent, Message, User
from app.services.ai_service import AIService
from app.services.prompt_service import StreamingDirectiveFilter
from tests.conftest import FakeAIService, auth_headers_for


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in raw_text.strip().split("\n\n"):
        if not frame.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in frame.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


class FakeStreamingAIService(FakeAIService):
    def __init__(self, chunks: list[str], fail_after: int | None = None):
        super().__init__()
        self.chunks = chunks
        self.fail_after = fail_after
        self.closed = False

    async def stream_response(self, messages: list[dict[str, str]]):
        self.calls.append(messages)
        try:
            for idx, chunk in enumerate(self.chunks):
                if self.fail_after is not None and idx >= self.fail_after:
                    raise AIServiceUnavailableError("Upstream stream failed.")
                yield chunk
        finally:
            self.closed = True


@pytest.mark.asyncio
async def test_streaming_directive_filter_strips_split_directive():
    flt = StreamingDirectiveFilter()
    chunks = [
        "Open the Reports ",
        "page and click Download.",
        "<ui_",
        'directive>{"navigate_to": "reports", ',
        '"proposed_action": null}</ui_directive>',
    ]
    visible = "".join(flt.feed(c) for c in chunks)
    tail, parsed = flt.finalize()
    visible += tail

    assert visible == "Open the Reports page and click Download."
    assert "<ui_directive>" not in visible
    assert parsed.answer == "Open the Reports page and click Download."
    assert parsed.navigate_to == "reports"


@pytest.mark.asyncio
async def test_stream_endpoint_emits_meta_deltas_done_and_persists(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    seeded_docs: dict,
    test_settings: Settings,
):
    from app.api.deps import get_ai_service, get_conversation_service
    from app.repositories.audit_repository import AuditRepository
    from app.repositories.conversation_repository import ConversationRepository
    from app.services.action_service import ActionService
    from app.services.conversation_service import ConversationService
    from app.services.prompt_service import PromptService
    from app.services.rag_service import RagService
    from app.integrations.embeddings import DeterministicBowEmbeddingProvider

    stream_ai = FakeStreamingAIService(
        chunks=[
            "Open the ",
            "Reports page ",
            "and click Download.",
            '<ui_directive>{"navigate_to": "reports", "proposed_action": null}</ui_directive>',
        ]
    )
    app = client._transport.app  # type: ignore[attr-defined]
    embedder = DeterministicBowEmbeddingProvider(dimension=384)

    def override_convo():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session, embedding_provider=embedder, settings=test_settings
            ),
            ai_service=stream_ai,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    app.dependency_overrides[get_ai_service] = lambda: stream_ai
    app.dependency_overrides[get_conversation_service] = override_convo

    headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    resp = await client.post(
        "/api/v1/chat/messages/stream",
        json={"message": "Where can I download my report?"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(resp.text)
    names = [name for name, _ in events]
    assert names[0] == "meta"
    assert "delta" in names
    assert names[-1] == "done"

    meta = events[0][1]
    assert meta["conversation_id"]
    assert any(s["document_title"] == "User Guide" for s in meta["sources"])

    combined_delta = "".join(p["delta"] for n, p in events if n == "delta")
    assert combined_delta == "Open the Reports page and click Download."
    assert "<ui_directive>" not in combined_delta

    done = events[-1][1]
    assert done["suggested_navigation"] == {"route_key": "reports", "label": "Open Reports"}

    msgs = (await db_session.execute(select(Message))).scalars().all()
    assert len(msgs) == 2
    assert msgs[0].role == "user"
    assert msgs[1].role == "assistant"
    assert msgs[1].status == "completed"
    assert msgs[1].content == "Open the Reports page and click Download."


@pytest.mark.asyncio
async def test_stream_endpoint_handles_empty_and_partial_errors_without_duplication(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    from app.api.deps import get_conversation_service
    from app.integrations.embeddings import DeterministicBowEmbeddingProvider
    from app.repositories.audit_repository import AuditRepository
    from app.repositories.conversation_repository import ConversationRepository
    from app.services.action_service import ActionService
    from app.services.conversation_service import ConversationService
    from app.services.prompt_service import PromptService
    from app.services.rag_service import RagService

    failing_ai = FakeStreamingAIService(chunks=["Partial ", "answer "], fail_after=1)
    app = client._transport.app  # type: ignore[attr-defined]
    embedder = DeterministicBowEmbeddingProvider(dimension=384)

    def override_convo():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session, embedding_provider=embedder, settings=test_settings
            ),
            ai_service=failing_ai,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    app.dependency_overrides[get_conversation_service] = override_convo
    headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    resp = await client.post(
        "/api/v1/chat/messages/stream",
        json={"message": "Trigger mid-stream error"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["error_code"] == "ai_service_unavailable"

    msgs = (await db_session.execute(select(Message))).scalars().all()
    assert len(msgs) == 2
    assert msgs[1].status == "failed"
    assert "Partial" in msgs[1].content


@pytest.mark.asyncio
async def test_stream_disconnect_closes_upstream_and_persists_partial_cancelled(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    from app.integrations.embeddings import DeterministicBowEmbeddingProvider
    from app.repositories.audit_repository import AuditRepository
    from app.repositories.conversation_repository import ConversationRepository
    from app.repositories.user_repository import UserRepository
    from app.schemas.chat import ChatRequest
    from app.services.action_service import ActionService
    from app.services.conversation_service import ConversationService
    from app.services.prompt_service import PromptService
    from app.services.rag_service import RagService

    stream_ai = FakeStreamingAIService(chunks=["First ", "Second ", "Third "])
    convo_repo = ConversationRepository(db_session)
    audit_repo = AuditRepository(db_session)
    service = ConversationService(
        convo_repo=convo_repo,
        audit_repo=audit_repo,
        rag_service=RagService(
            session=db_session,
            embedding_provider=DeterministicBowEmbeddingProvider(dimension=384),
            settings=test_settings,
        ),
        ai_service=stream_ai,  # type: ignore[arg-type]
        prompt_service=PromptService(),
        action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
        settings=test_settings,
    )

    alice_loaded = await UserRepository(db_session).get_by_id(seeded_users["alice"].id)
    assert alice_loaded is not None
    alice = UserRepository.to_authenticated_user(alice_loaded)
    prepared = await service.prepare_stream(ChatRequest(message="Stream cancel test"), alice)

    disconnect_calls = 0

    async def is_disconnected():
        nonlocal disconnect_calls
        disconnect_calls += 1
        return disconnect_calls >= 2

    collected = []
    async for frame in service.stream_events(
        prepared=prepared,
        user_question="Stream cancel test",
        current_user=alice,
        session=db_session,
        is_disconnected=is_disconnected,
    ):
        collected.append(frame)

    assert stream_ai.closed is True
    msgs = (await db_session.execute(select(Message))).scalars().all()
    assert len(msgs) == 2
    assert msgs[1].status == "cancelled"
    assert "First" in msgs[1].content

    audit = (
        await db_session.execute(
            select(AuditEvent).where(AuditEvent.event_type == "chat_stream_cancelled")
        )
    ).scalar_one_or_none()
    assert audit is not None


@pytest.mark.asyncio
async def test_stream_auth_and_ownership_enforced(
    client: AsyncClient,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    # Unauthenticated -> 401
    unauth = await client.post("/api/v1/chat/messages/stream", json={"message": "Hello"})
    assert unauth.status_code == 401

    # Alice creates a conversation
    alice_headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)
    bob_headers = auth_headers_for(seeded_users["bob"], ["user"], test_settings)
    r = await client.post(
        "/api/v1/chat/messages",
        json={"message": "Alice private chat"},
        headers=alice_headers,
    )
    convo_id = r.json()["conversation_id"]

    # Bob cannot stream into Alice's conversation -> 403
    bob_resp = await client.post(
        "/api/v1/chat/messages/stream",
        json={"conversation_id": convo_id, "message": "Hijack"},
        headers=bob_headers,
    )
    assert bob_resp.status_code == 403


@pytest.mark.asyncio
async def test_ai_service_stream_no_retry_after_first_chunk():
    class MockAsyncStream:
        def __init__(self, fail_after_first: bool = True):
            self.idx = 0
            self.fail_after_first = fail_after_first
            self.closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if self.idx == 0:
                self.idx += 1
                return SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content="Hello "))]
                )
            if self.fail_after_first:
                raise litellm.Timeout(
                    message="mid-stream timeout",
                    model="gemini/gemini-2.5-flash",
                    llm_provider="gemini",
                )
            raise StopAsyncIteration

        async def aclose(self):
            self.closed = True

    settings = Settings(
        app_env="test",
        ai_model="gemini/gemini-2.5-flash",
        gemini_api_key="fake-key",
        ai_max_retries=2,
    )
    service = AIService(settings=settings)
    stream_obj = MockAsyncStream(fail_after_first=True)
    mock_call = AsyncMock(return_value=stream_obj)

    received: list[str] = []
    with patch("app.services.ai_service.acompletion", new=mock_call):
        with pytest.raises(AIServiceUnavailableError):
            async for part in service.stream_response([{"role": "user", "content": "Hi"}]):
                received.append(part)

    assert received == ["Hello "]
    assert mock_call.call_count == 1
    assert stream_obj.closed is True


@pytest.mark.asyncio
async def test_stream_endpoint_handles_empty_stream(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    test_settings: Settings,
):
    from app.api.deps import get_conversation_service
    from app.integrations.embeddings import DeterministicBowEmbeddingProvider
    from app.repositories.audit_repository import AuditRepository
    from app.repositories.conversation_repository import ConversationRepository
    from app.services.action_service import ActionService
    from app.services.conversation_service import ConversationService
    from app.services.prompt_service import PromptService
    from app.services.rag_service import RagService

    empty_ai = FakeStreamingAIService(chunks=["   "])
    app = client._transport.app  # type: ignore[attr-defined]
    embedder = DeterministicBowEmbeddingProvider(dimension=384)

    def override_convo():
        convo_repo = ConversationRepository(db_session)
        audit_repo = AuditRepository(db_session)
        return ConversationService(
            convo_repo=convo_repo,
            audit_repo=audit_repo,
            rag_service=RagService(
                session=db_session, embedding_provider=embedder, settings=test_settings
            ),
            ai_service=empty_ai,  # type: ignore[arg-type]
            prompt_service=PromptService(),
            action_service=ActionService(convo_repo=convo_repo, audit_repo=audit_repo),
            settings=test_settings,
        )

    app.dependency_overrides[get_conversation_service] = override_convo
    headers = auth_headers_for(seeded_users["alice"], ["user"], test_settings)

    resp = await client.post(
        "/api/v1/chat/messages/stream",
        json={"message": "Empty response test"},
        headers=headers,
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["error_code"] == "ai_service_unavailable"

    msgs = (await db_session.execute(select(Message))).scalars().all()
    assert len(msgs) == 2
    assert msgs[1].status == "failed"
