"""Enumerations shared by chat persistence, execution tracking and SSE events."""

from __future__ import annotations

from enum import StrEnum


class ChatMode(StrEnum):
    AUTOMATIC = "automatic"
    DIRECT = "direct"


class AgentSlug(StrEnum):
    FORECASTING = "forecasting"
    INVENTORY = "inventory"
    ROUTING = "routing"
    PRICING = "pricing"
    RETAILER = "retailer"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class ExecutionStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {
            ExecutionStatus.COMPLETED,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLED,
        }


class ExecutionEventType(StrEnum):
    MESSAGE_QUEUED = "message_queued"
    STATUS = "status"
    TOKEN = "token"
    AGENT_UPDATE = "agent_update"
    APPROVAL_REQUIRED = "approval_required"
    COMPLETED = "completed"
    ERROR = "error"


class AuditAction(StrEnum):
    CONVERSATION_CREATED = "conversation.created"
    CONVERSATION_RENAMED = "conversation.renamed"
    CONVERSATION_DELETED = "conversation.deleted"
    MESSAGE_SENT = "message.sent"
    EXECUTION_QUEUED = "execution.queued"
    EXECUTION_STARTED = "execution.started"
    EXECUTION_COMPLETED = "execution.completed"
    EXECUTION_FAILED = "execution.failed"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_DECIDED = "approval.decided"
    APPROVAL_EXECUTED = "approval.executed"
