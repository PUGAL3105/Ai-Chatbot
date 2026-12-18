from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=8000)

    @field_validator("message")
    @classmethod
    def strip_and_require_content(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty or whitespace only.")
        return cleaned


class SourceReference(BaseModel):
    document_id: UUID
    document_title: str
    page: int
    section: str | None = None
    chunk_id: UUID
    score: float = 0.0


class NavigationAction(BaseModel):
    route_key: str
    label: str


class PendingAction(BaseModel):
    action_id: UUID
    action_type: str
    title: str
    summary: str
    payload: dict[str, Any]
    status: Literal["pending", "executed", "cancelled", "failed"]


class ChatResponse(BaseModel):
    success: bool = True
    conversation_id: UUID
    message_id: UUID
    answer: str
    sources: list[SourceReference] = Field(default_factory=list)
    suggested_navigation: NavigationAction | None = None
    pending_action: PendingAction | None = None
    booking_data: dict[str, Any] | None = None
    agent_steps: list[dict[str, Any]] = Field(default_factory=list)


class MessageOut(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: str
    feedback: Literal["helpful", "not_helpful"] | None = None
    sources: list[SourceReference] = Field(default_factory=list)
    suggested_navigation: NavigationAction | None = None
    pending_action: PendingAction | None = None
    created_at: datetime


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    last_message_preview: str | None = None
    last_message_at: datetime | None = None


class ConversationRenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty.")
        return cleaned


class ConversationDetail(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    message_id: UUID
    feedback: Literal["helpful", "not_helpful"]
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackResponse(BaseModel):
    success: bool = True
    message_id: UUID
    feedback: Literal["helpful", "not_helpful"]


class ActionConfirmRequest(BaseModel):
    confirm: bool


class ActionConfirmResponse(BaseModel):
    success: bool
    action_id: UUID
    status: Literal["pending", "executed", "cancelled", "failed"]
    message: str
    result: dict[str, Any] | None = None


class ChatStatusResponse(BaseModel):
    status: Literal["online", "degraded", "offline"]
    provider_configured: bool
    rag_enabled: bool = True
    allowed_routes: list[NavigationAction] = Field(default_factory=list)
