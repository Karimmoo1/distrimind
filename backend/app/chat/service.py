"""Chat, execution and audit operations with strict per-user ownership."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import HistoryMessage
from app.approvals.models import (
    AgentExecution,
    ApprovalRequest,
    AuditLog,
    ExecutionEvent,
)
from app.auth.dependencies import Principal
from app.chat.enums import (
    AgentSlug,
    AuditAction,
    ChatMode,
    ExecutionEventType,
    ExecutionStatus,
    MessageRole,
)
from app.chat.events import ExecutionEventBus, execution_event_bus
from app.chat.models import Conversation, Message
from app.chat.schemas import ConversationCreate, ConversationRename, SendMessageRequest
from app.core.errors import ResourceNotFoundError, ValidationError
from app.core.logging import logger
from app.db.base import utcnow
from app.memory.service import MemoryService, parse_remember_command

TERMINAL_BY_EVENT = {
    ExecutionEventType.COMPLETED: ExecutionStatus.COMPLETED,
    ExecutionEventType.ERROR: ExecutionStatus.FAILED,
    ExecutionEventType.APPROVAL_REQUIRED: ExecutionStatus.AWAITING_APPROVAL,
}

# Short-term memory: each earlier message is cut to this many characters.
HISTORY_MESSAGE_MAX_CHARS = 800
HISTORY_ROLES = (MessageRole.USER.value, MessageRole.ASSISTANT.value)


class ChatService:
    def __init__(
        self,
        session: AsyncSession,
        event_bus: ExecutionEventBus | None = None,
    ) -> None:
        self.session = session
        self.events = event_bus or execution_event_bus

    @staticmethod
    def _scope_snapshot(principal: Principal) -> dict[str, Any]:
        """Permissions captured at enqueue time; agents must enforce this snapshot."""
        if principal.is_manager:
            scope = "all"
        elif principal.is_retailer:
            scope = "own"
        else:
            scope = "assigned"
        return {
            "principal_user_id": str(principal.user_id),
            "email": principal.email,
            "role": principal.role.value,
            "scope": scope,
            "retailer_id": str(principal.retailer_id) if principal.retailer_id else None,
            "retailer_ids": sorted(str(item) for item in principal.assigned_retailer_ids),
        }

    async def _audit(
        self,
        action: AuditAction,
        resource_type: str,
        resource_id: uuid.UUID,
        *,
        actor: Principal,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.session.add(
            AuditLog(
                actor_user_id=actor.user_id,
                action=action.value,
                resource_type=resource_type,
                resource_id=str(resource_id),
                details=details or {},
            )
        )

    async def _owned_conversation(
        self, conversation_id: uuid.UUID, principal: Principal
    ) -> Conversation:
        conversation = await self.session.get(Conversation, conversation_id)
        if conversation is None or conversation.user_id != principal.user_id:
            raise ResourceNotFoundError("Conversation not found")
        return conversation

    async def create_conversation(
        self, principal: Principal, payload: ConversationCreate
    ) -> Conversation:
        conversation = Conversation(
            user_id=principal.user_id,
            title=payload.title.strip(),
            mode=payload.mode.value,
            agent_slug=payload.agent_slug.value if payload.agent_slug else None,
        )
        self.session.add(conversation)
        await self.session.flush()
        await self._audit(
            AuditAction.CONVERSATION_CREATED,
            "conversation",
            conversation.id,
            actor=principal,
            details={"mode": conversation.mode, "agent_slug": conversation.agent_slug},
        )
        await self.session.commit()
        logger.info(
            "conversation created",
            extra={"conversation_id": str(conversation.id), "user_id": str(principal.user_id)},
        )
        return conversation

    async def list_conversations(
        self, principal: Principal, *, page: int, page_size: int
    ) -> tuple[list[Conversation], int]:
        total = int(
            await self.session.scalar(
                select(func.count())
                .select_from(Conversation)
                .where(Conversation.user_id == principal.user_id)
            )
            or 0
        )
        rows = await self.session.scalars(
            select(Conversation)
            .where(Conversation.user_id == principal.user_id)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        return list(rows.all()), total

    async def get_conversation(
        self, conversation_id: uuid.UUID, principal: Principal
    ) -> Conversation:
        return await self._owned_conversation(conversation_id, principal)

    async def rename_conversation(
        self, conversation_id: uuid.UUID, principal: Principal, payload: ConversationRename
    ) -> Conversation:
        conversation = await self._owned_conversation(conversation_id, principal)
        conversation.title = payload.title.strip()
        await self._audit(
            AuditAction.CONVERSATION_RENAMED,
            "conversation",
            conversation.id,
            actor=principal,
        )
        await self.session.commit()
        return conversation

    async def delete_conversation(
        self, conversation_id: uuid.UUID, principal: Principal
    ) -> None:
        conversation = await self._owned_conversation(conversation_id, principal)
        # Explicit deletes keep SQLite test databases consistent; PostgreSQL also
        # has ON DELETE CASCADE for the same relationships in production.
        execution_ids = (
            await self.session.scalars(
                select(AgentExecution.id).where(
                    AgentExecution.conversation_id == conversation.id
                )
            )
        ).all()
        for execution_id in execution_ids:
            await self.session.execute(
                delete(ExecutionEvent).where(ExecutionEvent.execution_id == execution_id)
            )
            await self.session.execute(
                delete(ApprovalRequest).where(ApprovalRequest.execution_id == execution_id)
            )
        await self.session.execute(
            delete(AgentExecution).where(AgentExecution.conversation_id == conversation.id)
        )
        await self.session.execute(
            delete(Message).where(Message.conversation_id == conversation.id)
        )
        await self.session.delete(conversation)
        await self._audit(
            AuditAction.CONVERSATION_DELETED,
            "conversation",
            conversation.id,
            actor=principal,
        )
        await self.session.commit()
        logger.info(
            "conversation deleted",
            extra={"conversation_id": str(conversation.id), "user_id": str(principal.user_id)},
        )

    async def list_messages(
        self,
        conversation_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int,
        offset: int = 0,
    ) -> list[Message]:
        await self._owned_conversation(conversation_id, principal)
        rows = await self.session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows.all())

    async def recent_history(
        self,
        conversation_id: uuid.UUID,
        principal: Principal,
        *,
        current_message_id: uuid.UUID,
        max_messages: int,
        max_chars: int,
    ) -> list[HistoryMessage]:
        """Bounded user/assistant turns before the current message, oldest first."""
        # Ownership is checked before any message is read.
        await self._owned_conversation(conversation_id, principal)
        if max_messages <= 0 or max_chars <= 0:
            return []
        current = await self.session.get(Message, current_message_id)
        if current is None or current.conversation_id != conversation_id:
            raise ResourceNotFoundError("Message not found")
        rows = await self.session.scalars(
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.role.in_(HISTORY_ROLES),
                Message.id != current.id,
                Message.created_at <= current.created_at,
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(max_messages)
        )
        history = [
            HistoryMessage(
                role=row.role,  # type: ignore[arg-type]
                content=row.content[:HISTORY_MESSAGE_MAX_CHARS],
            )
            for row in reversed(rows.all())
        ]
        # Drop the oldest turns until the whole window fits the character budget.
        while history and sum(len(item.content) for item in history) > max_chars:
            history.pop(0)
        return history

    async def _next_sequence(self, execution_id: uuid.UUID) -> int:
        last = await self.session.scalar(
            select(func.max(ExecutionEvent.sequence)).where(
                ExecutionEvent.execution_id == execution_id
            )
        )
        return 0 if last is None else int(last) + 1

    async def _append_event(
        self,
        execution_id: uuid.UUID,
        event_type: ExecutionEventType,
        payload: dict[str, Any],
    ) -> ExecutionEvent:
        event = ExecutionEvent(
            execution_id=execution_id,
            sequence=await self._next_sequence(execution_id),
            event_type=event_type.value,
            payload=payload,
        )
        self.session.add(event)
        await self.session.flush()
        return event

    async def send_message(
        self,
        conversation_id: uuid.UUID,
        principal: Principal,
        payload: SendMessageRequest,
    ) -> tuple[Message, AgentExecution]:
        conversation = await self._owned_conversation(conversation_id, principal)
        content = payload.content.strip()
        if not content:
            raise ValidationError("Message content cannot be empty")
        mode = payload.mode or ChatMode(conversation.mode)
        agent_slug = payload.agent_slug or (
            conversation.agent_slug if mode == ChatMode.DIRECT else None
        )
        if mode == ChatMode.DIRECT and agent_slug is None:
            raise ValidationError("Direct mode requires an agent selection")
        agent_value = (
            agent_slug.value if isinstance(agent_slug, AgentSlug) else str(agent_slug)
        ) if agent_slug else None

        # Explicit long-term memory, checked only after the ownership check above.
        # A rejected fact (sensitive, too long, over the limit) fails the request
        # before anything is stored, so not even the chat message is written.
        fact = parse_remember_command(content)
        memory = None
        if fact is not None:
            memory, created = await MemoryService(self.session).save(
                principal, fact, commit=False
            )
            if not created:
                memory = None  # keep the original source of an existing fact

        message = Message(
            conversation_id=conversation.id,
            role=MessageRole.USER.value,
            content=content,
        )
        self.session.add(message)
        await self.session.flush()
        if memory is not None:
            memory.source_message_id = message.id

        execution = AgentExecution(
            conversation_id=conversation.id,
            message_id=message.id,
            user_id=principal.user_id,
            status=ExecutionStatus.QUEUED.value,
            mode=mode.value,
            agent_slug=agent_value,
            checkpoint_thread_id=f"conversation:{conversation.id}",
            request_payload={
                "content": content,
                "mode": mode.value,
                "agent_slug": agent_value,
                "scope": self._scope_snapshot(principal),
            },
        )
        self.session.add(execution)
        await self.session.flush()

        queued_event = await self._append_event(
            execution.id,
            ExecutionEventType.MESSAGE_QUEUED,
            {"message_id": str(message.id), "preview": content[:120]},
        )
        status_event = await self._append_event(
            execution.id,
            ExecutionEventType.STATUS,
            {"status": ExecutionStatus.QUEUED.value},
        )
        await self._audit(
            AuditAction.MESSAGE_SENT,
            "message",
            message.id,
            actor=principal,
            details={
                "conversation_id": str(conversation.id),
                "execution_id": str(execution.id),
                "mode": mode.value,
                "agent_slug": execution.agent_slug,
            },
        )
        await self.session.commit()

        self.events.publish(
            execution.id,
            {
                "id": str(queued_event.id),
                "sequence": queued_event.sequence,
                "event_type": queued_event.event_type,
                "payload": queued_event.payload,
            },
        )
        self.events.publish(
            execution.id,
            {
                "id": str(status_event.id),
                "sequence": status_event.sequence,
                "event_type": status_event.event_type,
                "payload": status_event.payload,
            },
        )
        logger.info(
            "message queued for execution",
            extra={"execution_id": str(execution.id), "conversation_id": str(conversation.id)},
        )
        return message, execution

    async def get_execution(
        self, execution_id: uuid.UUID, principal: Principal
    ) -> tuple[AgentExecution, list[ExecutionEvent]]:
        execution = await self.session.get(AgentExecution, execution_id)
        if execution is None or execution.user_id != principal.user_id:
            raise ResourceNotFoundError("Execution not found")
        events = (
            await self.session.scalars(
                select(ExecutionEvent)
                .where(ExecutionEvent.execution_id == execution_id)
                .order_by(ExecutionEvent.sequence.asc())
            )
        ).all()
        return execution, list(events)

    async def replay_events(
        self, execution_id: uuid.UUID, *, after_sequence: int = -1
    ) -> list[ExecutionEvent]:
        rows = await self.session.scalars(
            select(ExecutionEvent)
            .where(
                ExecutionEvent.execution_id == execution_id,
                ExecutionEvent.sequence > after_sequence,
            )
            .order_by(ExecutionEvent.sequence.asc())
        )
        return list(rows.all())

    async def record_event(
        self,
        execution_id: uuid.UUID,
        event_type: ExecutionEventType,
        payload: dict[str, Any],
        *,
        status: ExecutionStatus | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> ExecutionEvent:
        """Durable event Write API used by the LangGraph layer in later milestones."""
        execution = await self.session.get(AgentExecution, execution_id)
        if execution is None:
            raise ResourceNotFoundError("Execution not found")
        resolved_status = status or TERMINAL_BY_EVENT.get(event_type)
        now = datetime.now(timezone.utc)
        if resolved_status is not None:
            execution.status = resolved_status.value
            if resolved_status == ExecutionStatus.RUNNING and execution.started_at is None:
                execution.started_at = now
            if resolved_status.is_terminal and execution.finished_at is None:
                execution.finished_at = now
        if result is not None:
            execution.result_payload = result
        if error is not None:
            execution.error_message = error
        execution.updated_at = utcnow()
        event = await self._append_event(execution_id, event_type, payload)
        await self.session.commit()
        self.events.publish(
            execution_id,
            {
                "id": str(event.id),
                "sequence": event.sequence,
                "event_type": event.event_type,
                "payload": event.payload,
            },
        )
        return event
