import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
import json
import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AIServiceUnavailableError, AppError, AuthorizationError, NotFoundError
from app.core.metrics import metrics
from app.db.models import Conversation, Message
from app.repositories.audit_repository import AuditRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationDetail,
    ConversationSummary,
    FeedbackRequest,
    FeedbackResponse,
    MessageOut,
    NavigationAction,
    PendingAction,
    SourceReference,
)
from app.services.action_service import ActionService
from app.services.agent_orchestrator import AgentOrchestrator, is_agentic_command
from app.services.ai_service import AIService
from app.services.prompt_service import (
    PromptService,
    StreamingDirectiveFilter,
    detect_prompt_injection,
)
from app.services.rag_service import RagService

logger = logging.getLogger(__name__)


@dataclass
class PreparedChatTurn:
    conversation: Conversation
    sources: list[SourceReference]
    llm_messages: list[dict[str, str]]


def format_sse_event(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


class ConversationService:
    """Coordinates auth ownership checks, RAG retrieval, LiteLLM completion, and persistence."""

    def __init__(
        self,
        convo_repo: ConversationRepository,
        audit_repo: AuditRepository,
        rag_service: RagService,
        ai_service: AIService,
        prompt_service: PromptService,
        action_service: ActionService,
        settings: Settings | None = None,
    ) -> None:
        self.convo_repo = convo_repo
        self.audit_repo = audit_repo
        self.rag_service = rag_service
        self.ai_service = ai_service
        self.prompt_service = prompt_service
        self.action_service = action_service
        self.settings = settings or get_settings()

    async def _get_owned_conversation(
        self,
        conversation_id: UUID,
        current_user: AuthenticatedUser,
        include_messages: bool = False,
    ) -> Conversation:
        convo = await self.convo_repo.get_conversation(
            conversation_id, include_messages=include_messages
        )
        if convo is None:
            raise NotFoundError("Conversation not found.")
        if convo.user_id != current_user.id and not current_user.is_admin:
            await self.audit_repo.record(
                event_type="conversation_access_denied",
                resource_type="conversation",
                resource_id=str(conversation_id),
                outcome="denied",
                user_id=current_user.id,
            )
            raise AuthorizationError("You do not have access to this conversation.")
        return convo

    async def _prepare_turn(
        self,
        request: ChatRequest,
        current_user: AuthenticatedUser,
    ) -> PreparedChatTurn:
        if request.conversation_id is not None:
            conversation = await self._get_owned_conversation(
                request.conversation_id, current_user
            )
        else:
            title = request.message.strip().splitlines()[0][:80]
            conversation = await self.convo_repo.create_conversation(
                user_id=current_user.id, title=title
            )

        injection_flags = detect_prompt_injection(request.message)
        if injection_flags:
            logger.warning(
                "prompt_injection_pattern_detected flags=%s", injection_flags
            )
            await self.audit_repo.record(
                event_type="prompt_injection_flagged",
                resource_type="conversation",
                resource_id=str(conversation.id),
                outcome="flagged",
                user_id=current_user.id,
                metadata={"flags": injection_flags},
            )

        recent_msgs = await self.convo_repo.get_recent_messages(
            conversation.id, limit=self.settings.conversation_context_messages
        )
        history = [{"role": m.role, "content": m.content} for m in recent_msgs]

        retrieved_chunks, sources = await self.rag_service.retrieve_for_user(
            query=request.message,
            current_user=current_user,
        )

        llm_messages = self.prompt_service.build_messages(
            user_question=request.message,
            history=history,
            retrieved_chunks=retrieved_chunks,
        )
        return PreparedChatTurn(
            conversation=conversation,
            sources=sources,
            llm_messages=llm_messages,
        )

    async def process_message(
        self,
        request: ChatRequest,
        current_user: AuthenticatedUser,
    ) -> ChatResponse:
        prepared = await self._prepare_turn(request, current_user)
        conversation = prepared.conversation
        sources = prepared.sources

        ai_result = await self.ai_service.generate_response(prepared.llm_messages)
        parsed = self.prompt_service.parse_output(ai_result.content)
        nav_action = self.action_service.validate_navigation(parsed.navigate_to)

        await self.convo_repo.add_message(
            conversation=conversation,
            role="user",
            content=request.message,
            status="completed",
        )
        assistant_msg = await self.convo_repo.add_message(
            conversation=conversation,
            role="assistant",
            content=parsed.answer,
            model_alias=ai_result.model_alias,
            status="completed",
            token_usage=ai_result.token_usage,
            suggested_navigation=(
                nav_action.model_dump() if nav_action is not None else None
            ),
        )

        if sources:
            await self.convo_repo.add_message_sources(
                message_id=assistant_msg.id,
                sources=[s.model_dump() for s in sources],
            )

        pending_action = await self.action_service.stage_proposed_action(
            proposed_action=parsed.proposed_action,
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            current_user=current_user,
        )

        await self.audit_repo.record(
            event_type="chat_message_completed",
            resource_type="conversation",
            resource_id=str(conversation.id),
            outcome="success",
            user_id=current_user.id,
            metadata={
                "model_alias": ai_result.model_alias,
                "latency_ms": ai_result.latency_ms,
                "source_count": len(sources),
            },
        )

        return ChatResponse(
            success=True,
            conversation_id=conversation.id,
            message_id=assistant_msg.id,
            answer=parsed.answer,
            sources=sources,
            suggested_navigation=nav_action,
            pending_action=pending_action,
        )

    async def prepare_stream(
        self,
        request: ChatRequest,
        current_user: AuthenticatedUser,
    ) -> PreparedChatTurn:
        return await self._prepare_turn(request, current_user)

    async def stream_events(
        self,
        prepared: PreparedChatTurn,
        user_question: str,
        current_user: AuthenticatedUser,
        session: AsyncSession,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> AsyncIterator[str]:
        conversation = prepared.conversation
        sources = prepared.sources
        model_alias = self.settings.ai_model

        await self.convo_repo.add_message(
            conversation=conversation,
            role="user",
            content=user_question,
            status="completed",
        )
        assistant_msg = await self.convo_repo.add_message(
            conversation=conversation,
            role="assistant",
            content="",
            model_alias=model_alias,
            status="streaming",
        )
        if sources:
            await self.convo_repo.add_message_sources(
                message_id=assistant_msg.id,
                sources=[s.model_dump() for s in sources],
            )

        yield format_sse_event(
            "meta",
            {
                "conversation_id": str(conversation.id),
                "sources": [s.model_dump(mode="json") for s in sources],
            },
        )

        directive_filter = StreamingDirectiveFilter()
        stream_iter = None
        was_cancelled = False
        await metrics.sse_started()

        try:
            if hasattr(self.ai_service, "generate_agent_step"):
                orchestrator = AgentOrchestrator(
                    session=session,
                    ai_service=self.ai_service,
                    audit_repo=self.audit_repo,
                    action_service=self.action_service,
                    settings=self.settings,
                )
                rag_context = ""
                if prepared.sources and prepared.llm_messages:
                    rag_context = prepared.llm_messages[-1].get("content", "")
                agent_result: dict | None = None
                async for ev_name, ev_payload in orchestrator.stream_execute(
                    command=user_question,
                    current_user=current_user,
                    session_id=str(conversation.id),
                    rag_context=rag_context,
                ):
                    if await is_disconnected():
                        was_cancelled = True
                        assistant_msg.content = "(Response cancelled before completion.)"
                        assistant_msg.status = "cancelled"
                        await session.commit()
                        return
                    if ev_name == "agent.result":
                        agent_result = ev_payload
                    else:
                        yield format_sse_event(ev_name, ev_payload)

                if agent_result is None or not agent_result.get("answer", "").strip():
                    raise AIServiceUnavailableError("The assistant returned an empty response.")

                answer_text = agent_result["answer"]
                yield format_sse_event("delta", {"delta": answer_text})

                assistant_msg.content = answer_text
                assistant_msg.status = "completed"
                pending_action = await self.action_service.stage_proposed_action(
                    proposed_action=agent_result.get("pending_action_spec"),
                    conversation_id=conversation.id,
                    message_id=assistant_msg.id,
                    current_user=current_user,
                )
                await self.audit_repo.record(
                    event_type="chat_agent_completed",
                    resource_type="conversation",
                    resource_id=str(conversation.id),
                    outcome="success",
                    user_id=current_user.id,
                    metadata={"tool_calls": agent_result.get("tool_calls_count", 0)},
                )
                await session.commit()
                from datetime import datetime, timezone
                from app.services.redis_memory import RedisAgentMemory

                await RedisAgentMemory(self.settings).record_persistence_success(
                    datetime.now(timezone.utc).isoformat()
                )

                yield format_sse_event(
                    "done",
                    {
                        "message_id": str(assistant_msg.id),
                        "suggested_navigation": None,
                        "pending_action": (
                            pending_action.model_dump(mode="json")
                            if pending_action is not None
                            else None
                        ),
                        "booking_data": agent_result.get("booking_data"),
                        "frontend_action": agent_result.get("frontend_action"),
                    },
                )
                return

            stream_iter = self.ai_service.stream_response(prepared.llm_messages)
            async for raw_chunk in stream_iter:
                if await is_disconnected():
                    was_cancelled = True
                    partial = directive_filter.current_visible_text()
                    assistant_msg.content = (
                        partial or "(Response cancelled before completion.)"
                    )
                    assistant_msg.status = "cancelled"
                    await self.audit_repo.record(
                        event_type="chat_stream_cancelled",
                        resource_type="conversation",
                        resource_id=str(conversation.id),
                        outcome="cancelled",
                        user_id=current_user.id,
                        metadata={"partial_length": len(partial)},
                    )
                    await session.commit()
                    return

                visible_delta = directive_filter.feed(raw_chunk)
                if visible_delta:
                    yield format_sse_event("delta", {"delta": visible_delta})

            flushed_tail, parsed = directive_filter.finalize()
            if flushed_tail:
                yield format_sse_event("delta", {"delta": flushed_tail})

            if not parsed.answer.strip():
                raise AIServiceUnavailableError("The assistant returned an empty response.")

            nav_action = self.action_service.validate_navigation(parsed.navigate_to)
            assistant_msg.content = parsed.answer
            assistant_msg.status = "completed"
            assistant_msg.suggested_navigation = (
                nav_action.model_dump() if nav_action is not None else None
            )

            pending_action = await self.action_service.stage_proposed_action(
                proposed_action=parsed.proposed_action,
                conversation_id=conversation.id,
                message_id=assistant_msg.id,
                current_user=current_user,
            )

            await self.audit_repo.record(
                event_type="chat_stream_completed",
                resource_type="conversation",
                resource_id=str(conversation.id),
                outcome="success",
                user_id=current_user.id,
                metadata={"model_alias": model_alias, "source_count": len(sources)},
            )
            await session.commit()

            yield format_sse_event(
                "done",
                {
                    "message_id": str(assistant_msg.id),
                    "suggested_navigation": (
                        nav_action.model_dump() if nav_action is not None else None
                    ),
                    "pending_action": (
                        pending_action.model_dump(mode="json")
                        if pending_action is not None
                        else None
                    ),
                },
            )

        except asyncio.CancelledError:
            was_cancelled = True
            partial = directive_filter.current_visible_text()
            assistant_msg.content = partial or "(Response cancelled before completion.)"
            assistant_msg.status = "cancelled"
            await self.audit_repo.record(
                event_type="chat_stream_cancelled",
                resource_type="conversation",
                resource_id=str(conversation.id),
                outcome="cancelled",
                user_id=current_user.id,
                metadata={"partial_length": len(partial)},
            )
            await session.commit()
            raise

        except AppError as exc:
            partial = directive_filter.current_visible_text()
            assistant_msg.content = partial or "(Assistant response failed.)"
            assistant_msg.status = "failed"
            await self.audit_repo.record(
                event_type="chat_stream_failed",
                resource_type="conversation",
                resource_id=str(conversation.id),
                outcome="failed",
                user_id=current_user.id,
                metadata={"error_code": exc.error_code},
            )
            await session.commit()
            yield format_sse_event(
                "error",
                {"error_code": exc.error_code, "detail": exc.safe_message},
            )

        except Exception as exc:
            logger.error("chat_stream_unexpected_error type=%s", type(exc).__name__)
            partial = directive_filter.current_visible_text()
            assistant_msg.content = partial or "(Assistant response failed.)"
            assistant_msg.status = "failed"
            await self.audit_repo.record(
                event_type="chat_stream_failed",
                resource_type="conversation",
                resource_id=str(conversation.id),
                outcome="failed",
                user_id=current_user.id,
                metadata={"error_code": "internal_error"},
            )
            await session.commit()
            yield format_sse_event(
                "error",
                {
                    "error_code": "ai_service_unavailable",
                    "detail": "The assistant is temporarily unavailable. Please try again shortly.",
                },
            )

        finally:
            await metrics.sse_finished(cancelled=was_cancelled)
            if stream_iter is not None:
                aclose = getattr(stream_iter, "aclose", None)
                if callable(aclose):
                    try:
                        await aclose()
                    except Exception:
                        pass

    async def list_conversations(
        self, current_user: AuthenticatedUser
    ) -> list[ConversationSummary]:
        from app.services.memory_settings_service import MemorySettingsService

        mem_cfg = await MemorySettingsService(
            self.convo_repo.session, self.settings
        ).get_settings()
        if not mem_cfg.get("show_previous_conversations", True):
            return []
        max_display = int(mem_cfg.get("max_conversations_displayed", 20))
        rows = await self.convo_repo.list_user_conversations(current_user.id)
        return [
            ConversationSummary(
                id=convo.id,
                title=convo.title,
                created_at=convo.created_at,
                updated_at=convo.updated_at,
                message_count=count,
                last_message_preview=preview,
                last_message_at=last_at,
            )
            for convo, count, preview, last_at in rows[:max_display]
        ]

    async def rename_conversation(
        self,
        conversation_id: UUID,
        title: str,
        current_user: AuthenticatedUser,
    ) -> ConversationSummary:
        convo = await self._get_owned_conversation(conversation_id, current_user)
        await self.convo_repo.rename_conversation(convo, title)
        await self.audit_repo.record(
            event_type="conversation_renamed",
            resource_type="conversation",
            resource_id=str(conversation_id),
            outcome="success",
            user_id=current_user.id,
        )
        rows = await self.convo_repo.list_user_conversations(current_user.id)
        for item, count, preview, last_at in rows:
            if item.id == convo.id:
                return ConversationSummary(
                    id=item.id,
                    title=item.title,
                    created_at=item.created_at,
                    updated_at=item.updated_at,
                    message_count=count,
                    last_message_preview=preview,
                    last_message_at=last_at,
                )
        return ConversationSummary(
            id=convo.id,
            title=convo.title,
            created_at=convo.created_at,
            updated_at=convo.updated_at,
        )

    async def get_conversation_detail(
        self, conversation_id: UUID, current_user: AuthenticatedUser
    ) -> ConversationDetail:
        convo = await self._get_owned_conversation(
            conversation_id, current_user, include_messages=True
        )
        return ConversationDetail(
            id=convo.id,
            title=convo.title,
            created_at=convo.created_at,
            updated_at=convo.updated_at,
            messages=[self._serialize_message(m) for m in convo.messages],
        )

    async def delete_conversation(
        self, conversation_id: UUID, current_user: AuthenticatedUser
    ) -> None:
        convo = await self._get_owned_conversation(conversation_id, current_user)
        await self.convo_repo.soft_delete_conversation(convo)
        from app.services.redis_memory import RedisAgentMemory

        await RedisAgentMemory(self.settings).clear_session(
            str(current_user.id), str(conversation_id)
        )
        await self.audit_repo.record(
            event_type="conversation_deleted",
            resource_type="conversation",
            resource_id=str(conversation_id),
            outcome="success",
            user_id=current_user.id,
        )

    async def submit_feedback(
        self, request: FeedbackRequest, current_user: AuthenticatedUser
    ) -> FeedbackResponse:
        msg = await self.convo_repo.get_message_with_conversation(request.message_id)
        if msg is None or msg.conversation.is_deleted:
            raise NotFoundError("Message not found.")
        if msg.conversation.user_id != current_user.id and not current_user.is_admin:
            raise AuthorizationError("You do not have access to this message.")

        msg.feedback = request.feedback
        msg.feedback_comment = request.comment
        await self.audit_repo.record(
            event_type="message_feedback",
            resource_type="message",
            resource_id=str(msg.id),
            outcome=request.feedback,
            user_id=current_user.id,
        )
        return FeedbackResponse(
            success=True,
            message_id=msg.id,
            feedback=request.feedback,
        )

    @staticmethod
    def _serialize_message(msg: Message) -> MessageOut:
        sources = [
            SourceReference(
                document_id=src.document_id,
                document_title=src.document_title,
                page=src.page,
                section=src.section,
                chunk_id=src.chunk_id,
                score=src.score,
            )
            for src in msg.sources
        ]
        nav = (
            NavigationAction(**msg.suggested_navigation)
            if msg.suggested_navigation
            else None
        )
        pending = None
        if msg.action_records:
            latest = msg.action_records[-1]
            pending = PendingAction(
                action_id=latest.id,
                action_type=latest.action_type,
                title=latest.title,
                summary=latest.summary,
                payload=latest.payload,
                status=latest.status,  # type: ignore[arg-type]
            )
        return MessageOut(
            id=msg.id,
            role=msg.role,  # type: ignore[arg-type]
            content=msg.content,
            status=msg.status,
            feedback=msg.feedback,  # type: ignore[arg-type]
            sources=sources,
            suggested_navigation=nav,
            pending_action=pending,
            created_at=msg.created_at,
        )
