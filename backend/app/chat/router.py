"""Chat and SSE APIs. All handlers enforce ownership of the conversation."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.approvals.models import AgentExecution
from app.auth.dependencies import CurrentPrincipal
from app.chat import schemas
from app.chat.enums import ExecutionEventType, ExecutionStatus
from app.chat.events import execution_event_bus, sse_frame
from app.chat.service import ChatService
from app.core.config import get_settings
from app.core.logging import logger
from app.core.responses import paginated, success
from app.db.session import get_session, get_session_factory
from app.workers.dispatch import ExecutionDispatcher, get_http_execution_dispatcher

router = APIRouter(prefix="/chat", tags=["chat"])


def _service(session: AsyncSession = Depends(get_session)) -> ChatService:
    return ChatService(session)


@router.post("/conversations", summary="Create a conversation")
async def create_conversation(
    request: Request,
    payload: schemas.ConversationCreate,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    conversation = await service.create_conversation(principal, payload)
    return success(request, schemas.ConversationResult.model_validate(conversation).model_dump(mode="json"))


@router.get("/conversations", summary="List my conversations")
async def list_conversations(
    request: Request,
    principal: CurrentPrincipal,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    service: ChatService = Depends(_service),
) -> dict:
    rows, total = await service.list_conversations(principal, page=page, page_size=page_size)
    return paginated(
        request,
        [schemas.ConversationResult.model_validate(row).model_dump(mode="json") for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/conversations/{conversation_id}", summary="Retrieve a conversation")
async def get_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    conversation = await service.get_conversation(conversation_id, principal)
    return success(request, schemas.ConversationResult.model_validate(conversation).model_dump(mode="json"))


@router.patch("/conversations/{conversation_id}", summary="Rename a conversation")
async def rename_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    payload: schemas.ConversationRename,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    conversation = await service.rename_conversation(conversation_id, principal, payload)
    return success(request, schemas.ConversationResult.model_validate(conversation).model_dump(mode="json"))


@router.delete("/conversations/{conversation_id}", summary="Delete a conversation")
async def delete_conversation(
    request: Request,
    conversation_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    await service.delete_conversation(conversation_id, principal)
    return success(request, {"id": str(conversation_id), "deleted": True})


@router.get("/conversations/{conversation_id}/messages", summary="Conversation history")
async def list_messages(
    request: Request,
    conversation_id: uuid.UUID,
    principal: CurrentPrincipal,
    limit: int = Query(200, ge=1, le=1_000),
    offset: int = Query(0, ge=0),
    service: ChatService = Depends(_service),
) -> dict:
    rows = await service.list_messages(conversation_id, principal, limit=limit, offset=offset)
    return success(
        request,
        [schemas.MessageResult.model_validate(row).model_dump(mode="json") for row in rows],
    )


@router.post("/conversations/{conversation_id}/messages", summary="Send a message")
async def send_message(
    request: Request,
    conversation_id: uuid.UUID,
    payload: schemas.SendMessageRequest,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    message, execution = await service.send_message(conversation_id, principal, payload)
    return success(
        request,
        {
            "message": schemas.MessageResult.model_validate(message).model_dump(mode="json"),
            "execution": schemas.ExecutionResult.model_validate(execution).model_dump(mode="json"),
        },
    )


@router.get("/executions/{execution_id}", summary="Execution status and durable events")
async def get_execution(
    request: Request,
    execution_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: ChatService = Depends(_service),
) -> dict:
    execution, events = await service.get_execution(execution_id, principal)
    data = schemas.ExecutionResult.model_validate(execution).model_dump(mode="json")
    data["events"] = [
        schemas.ExecutionEventResult.model_validate(event).model_dump(mode="json")
        for event in events
    ]
    return success(request, data)


@router.post("/executions/{execution_id}/run", summary="Run a queued execution through the orchestrator")
async def run_execution(
    request: Request,
    execution_id: uuid.UUID,
    principal: CurrentPrincipal,
    service: Annotated[ChatService, Depends(_service)],
    dispatcher: Annotated[ExecutionDispatcher, Depends(get_http_execution_dispatcher)],
) -> dict:
    # Ownership is checked before any graph work starts.
    await service.get_execution(execution_id, principal)
    status = await dispatcher.run(execution_id)
    task_id = status.get("celery_task_id")
    if task_id:
        execution = await service.session.get(AgentExecution, execution_id)
        if execution is not None:
            execution.celery_task_id = str(task_id)
            await service.session.commit()
    return success(request, status)


@router.post("/conversations/{conversation_id}/stream", summary="Send a message and stream execution events")
async def stream_message(
    conversation_id: uuid.UUID,
    payload: schemas.SendMessageRequest,
    principal: CurrentPrincipal,
    snapshot: bool = Query(
        False,
        description="Replay durable events and close; useful for reconnecting clients",
    ),
    service: ChatService = Depends(_service),
) -> StreamingResponse:
    message, execution = await service.send_message(conversation_id, principal, payload)
    bus = execution_event_bus
    settings = get_settings()

    async def generate() -> AsyncIterator[str]:
        queue = bus.subscribe(execution.id)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + settings.chat_stream_timeout_seconds
        last_sequence = -1
        try:
            yield sse_frame(
                "status",
                {
                    "execution_id": str(execution.id),
                    "conversation_id": str(execution.conversation_id),
                    "message_id": str(message.id),
                    "status": ExecutionStatus.QUEUED.value,
                },
            )
            # One independent session: the request-scoped session may be closed
            # once the streaming response starts.
            factory = get_session_factory()
            async with factory() as stream_session:
                stream_service = ChatService(stream_session, bus)
                for stored in await stream_service.replay_events(execution.id):
                    last_sequence = stored.sequence
                    yield sse_frame(
                        stored.event_type,
                        {
                            "execution_id": str(execution.id),
                            "sequence": stored.sequence,
                            "payload": stored.payload,
                        },
                        event_id=str(stored.id),
                    )
                while not snapshot:
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        yield sse_frame(
                            ExecutionEventType.ERROR.value,
                            {
                                "execution_id": str(execution.id),
                                "code": "STREAM_TIMEOUT",
                                "message": "Stream exceeded its maximum duration; reconnect to resume",
                            },
                        )
                        break
                    try:
                        item: dict[str, Any] = await asyncio.wait_for(
                            queue.get(), timeout=settings.chat_stream_heartbeat_seconds
                        )
                    except TimeoutError:
                        yield ": ping\n\n"
                        current = await stream_session.get(AgentExecution, execution.id)
                        if current is None or ExecutionStatus(current.status).is_terminal:
                            break
                        continue
                    if item["sequence"] <= last_sequence:
                        continue
                    last_sequence = item["sequence"]
                    yield sse_frame(
                        item["event_type"],
                        {"execution_id": str(execution.id), **item},
                        event_id=item["id"],
                    )
                    if item["event_type"] in {
                        ExecutionEventType.COMPLETED.value,
                        ExecutionEventType.ERROR.value,
                    }:
                        break
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - defensive streaming guard
            logger.exception(
                "SSE stream failed", extra={"execution_id": str(execution.id)}
            )
            yield sse_frame(
                ExecutionEventType.ERROR.value,
                {"execution_id": str(execution.id), "code": "STREAM_FAILED", "message": str(exc)},
            )
        finally:
            bus.unsubscribe(execution.id, queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
