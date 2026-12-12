from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    enforce_chat_rate_limit,
    get_action_service,
    get_conversation_service,
    get_current_user,
)
from app.db.session import get_db_session
from app.repositories.user_repository import AuthenticatedUser
from app.schemas.chat import (
    ActionConfirmRequest,
    ActionConfirmResponse,
    ChatRequest,
    ChatResponse,
    ConversationDetail,
    ConversationRenameRequest,
    ConversationSummary,
    FeedbackRequest,
    FeedbackResponse,
)
from app.services.action_service import ActionService
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/api/v1/chat", tags=["Chat"])


@router.post(
    "/messages",
    response_model=ChatResponse,
    dependencies=[Depends(enforce_chat_rate_limit)],
)
async def send_message(
    request: ChatRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    session: AsyncSession = Depends(get_db_session),
) -> ChatResponse:
    response = await service.process_message(request=request, current_user=current_user)
    await session.commit()
    return response


@router.post(
    "/messages/stream",
    dependencies=[Depends(enforce_chat_rate_limit)],
)
async def send_message_stream(
    chat_request: ChatRequest,
    http_request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    prepared = await service.prepare_stream(
        request=chat_request, current_user=current_user
    )
    await session.commit()
    return StreamingResponse(
        service.stream_events(
            prepared=prepared,
            user_question=chat_request.message,
            current_user=current_user,
            session=session,
            is_disconnected=http_request.is_disconnected,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", response_model=list[ConversationSummary])
async def list_conversations(
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
) -> list[ConversationSummary]:
    return await service.list_conversations(current_user=current_user)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
) -> ConversationDetail:
    return await service.get_conversation_detail(
        conversation_id=conversation_id, current_user=current_user
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
async def rename_conversation(
    conversation_id: UUID,
    request: ConversationRenameRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationSummary:
    summary = await service.rename_conversation(
        conversation_id=conversation_id,
        title=request.title,
        current_user=current_user,
    )
    await session.commit()
    return summary


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_conversation(
    conversation_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await service.delete_conversation(
        conversation_id=conversation_id, current_user=current_user
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/feedback", response_model=FeedbackResponse)
async def submit_feedback(
    request: FeedbackRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
    session: AsyncSession = Depends(get_db_session),
) -> FeedbackResponse:
    result = await service.submit_feedback(request=request, current_user=current_user)
    await session.commit()
    return result


@router.post("/actions/{action_id}/confirm", response_model=ActionConfirmResponse)
async def confirm_action(
    action_id: UUID,
    request: ActionConfirmRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    action_service: ActionService = Depends(get_action_service),
    session: AsyncSession = Depends(get_db_session),
) -> ActionConfirmResponse:
    result = await action_service.confirm_action(
        action_id=action_id, confirm=request.confirm, current_user=current_user
    )
    await session.commit()
    return result
