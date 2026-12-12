from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import ActionRecord, Conversation, Message, MessageSource


class ConversationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_conversation(self, user_id: UUID, title: str) -> Conversation:
        convo = Conversation(user_id=user_id, title=title[:200])
        self.session.add(convo)
        await self.session.flush()
        return convo

    async def get_conversation(
        self, conversation_id: UUID, include_messages: bool = False
    ) -> Conversation | None:
        stmt = select(Conversation).where(
            Conversation.id == conversation_id, Conversation.is_deleted.is_(False)
        )
        if include_messages:
            stmt = stmt.options(
                selectinload(Conversation.messages).selectinload(Message.sources),
                selectinload(Conversation.messages).selectinload(Message.action_records),
            )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_user_conversations(
        self, user_id: UUID, limit: int = 50
    ) -> list[tuple[Conversation, int, str | None, datetime | None]]:
        count_subq = (
            select(
                Message.conversation_id,
                func.count(Message.id).label("msg_count"),
                func.max(Message.created_at).label("last_at"),
            )
            .group_by(Message.conversation_id)
            .subquery()
        )
        stmt = (
            select(
                Conversation,
                func.coalesce(count_subq.c.msg_count, 0).label("msg_count"),
                count_subq.c.last_at,
            )
            .outerjoin(count_subq, Conversation.id == count_subq.c.conversation_id)
            .where(Conversation.user_id == user_id, Conversation.is_deleted.is_(False))
            .order_by(Conversation.updated_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        rows = result.all()

        enriched: list[tuple[Conversation, int, str | None, datetime | None]] = []
        for convo, msg_count, last_at in rows:
            preview: str | None = None
            if int(msg_count) > 0:
                last_msg_stmt = (
                    select(Message.content)
                    .where(Message.conversation_id == convo.id)
                    .order_by(Message.created_at.desc())
                    .limit(1)
                )
                last_content = (await self.session.execute(last_msg_stmt)).scalar_one_or_none()
                if isinstance(last_content, str):
                    preview = last_content.strip().replace("\n", " ")[:100]
            enriched.append((convo, int(msg_count), preview, last_at))
        return enriched

    async def rename_conversation(
        self, conversation: Conversation, title: str
    ) -> Conversation:
        conversation.title = title[:200]
        conversation.updated_at = datetime.now(timezone.utc)
        await self.session.flush()
        return conversation

    async def soft_delete_conversation(self, conversation: Conversation) -> None:
        conversation.is_deleted = True
        conversation.updated_at = datetime.now(timezone.utc)
        await self.session.flush()

    async def add_message(
        self,
        conversation: Conversation,
        role: str,
        content: str,
        model_alias: str | None = None,
        status: str = "completed",
        token_usage: dict[str, Any] | None = None,
        suggested_navigation: dict[str, str] | None = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation.id,
            role=role,
            content=content,
            model_alias=model_alias,
            status=status,
            token_usage=token_usage,
            suggested_navigation=suggested_navigation,
        )
        conversation.updated_at = datetime.now(timezone.utc)
        self.session.add(msg)
        await self.session.flush()
        return msg

    async def get_recent_messages(
        self, conversation_id: UUID, limit: int
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        rows = list(result.scalars().all())
        rows.reverse()
        return rows

    async def get_message_with_conversation(self, message_id: UUID) -> Message | None:
        stmt = (
            select(Message)
            .where(Message.id == message_id)
            .options(selectinload(Message.conversation))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def add_message_sources(
        self, message_id: UUID, sources: list[dict[str, Any]]
    ) -> list[MessageSource]:
        created: list[MessageSource] = []
        for src in sources:
            item = MessageSource(
                message_id=message_id,
                document_id=src["document_id"],
                chunk_id=src["chunk_id"],
                document_title=src["document_title"],
                page=src["page"],
                section=src.get("section"),
                score=src.get("score", 0.0),
            )
            self.session.add(item)
            created.append(item)
        await self.session.flush()
        return created

    async def create_action_record(
        self,
        conversation_id: UUID,
        message_id: UUID,
        user_id: UUID,
        action_type: str,
        title: str,
        summary: str,
        payload: dict[str, Any],
    ) -> ActionRecord:
        record = ActionRecord(
            conversation_id=conversation_id,
            message_id=message_id,
            user_id=user_id,
            action_type=action_type,
            title=title,
            summary=summary,
            payload=payload,
            status="pending",
        )
        self.session.add(record)
        await self.session.flush()
        return record

    async def get_action_record(self, action_id: UUID) -> ActionRecord | None:
        stmt = select(ActionRecord).where(ActionRecord.id == action_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
