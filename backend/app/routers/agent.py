import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from anyio import CancelScope
from fastapi import APIRouter, Depends, Query, Request, Response
from loguru import logger

from app.errors import AppError
from app.schemas.agent import (
    AgentConnection,
    AgentConversationHistory,
    AgentConversationPage,
    AgentSelection,
    AgentStreamCompleted,
    AgentStreamError,
    AgentStreamEvent,
)
from app.schemas.agent_task import (
    ACTIVE_TASK_STATUSES,
    AgentTaskEvent,
    AgentTaskPage,
    AgentTaskSnapshot,
    AgentTaskSubmission,
    TaskScopeId,
)
from app.schemas.chat import ChatMessage, ChatReply
from app.services.agent import AgentServiceDep
from app.services.agent_tasks import AgentTaskServiceDep

from .chat import wait_for_chat_reply

router = APIRouter(tags=["agent"])


@router.get("/agent/connection", response_model=AgentConnection)
async def get_agent_connection(
    service: AgentServiceDep, tasks: AgentTaskServiceDep
) -> AgentConnection:
    connection = await service.connection()
    if connection.harness is not None:
        connection.task_scope_id = await tasks.connection_scope()
        connection.task_submission_enabled = bool(
            connection.task_scope_id and tasks.submissions_enabled
        )
    return connection


@router.put("/agent/connection", response_model=AgentConnection)
async def configure_agent(
    payload: AgentSelection, service: AgentServiceDep, tasks: AgentTaskServiceDep
) -> AgentConnection:
    connection = await service.configure(payload)
    if connection.harness is not None:
        connection.task_scope_id = await tasks.connection_scope()
        connection.task_submission_enabled = bool(
            connection.task_scope_id and tasks.submissions_enabled
        )
    return connection


@router.get("/agent/conversations", response_model=AgentConversationPage)
async def list_agent_conversations(
    service: AgentServiceDep,
    cursor: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
) -> AgentConversationPage:
    return await service.conversations(cursor)


@router.get("/agent/conversations/{conversation_id}", response_model=AgentConversationHistory)
async def get_agent_conversation(
    conversation_id: UUID,
    service: AgentServiceDep,
    cursor: Annotated[str | None, Query(min_length=1, max_length=1024)] = None,
) -> AgentConversationHistory:
    return await service.history(conversation_id, cursor)


@router.post("/agent/messages", response_model=ChatReply)
async def send_agent_message(
    request: Request, payload: ChatMessage, service: AgentServiceDep, tasks: AgentTaskServiceDep
) -> ChatReply | Response:
    async def send() -> ChatReply:
        async with tasks.legacy_slot() as progress:
            return await service.send(payload, progress=progress)

    return await wait_for_chat_reply(request, asyncio.create_task(send()))


async def agent_stream_events(
    payload: ChatMessage, service: AgentServiceDep, tasks: AgentTaskServiceDep
) -> AsyncIterator[asyncio.Queue[AgentStreamEvent]]:
    queue: asyncio.Queue[AgentStreamEvent] = asyncio.Queue(maxsize=8)

    async def produce_events() -> None:
        terminal_event: AgentStreamCompleted | AgentStreamError
        try:
            async with tasks.legacy_slot() as progress:
                reply = await service.send(payload, publish=queue.put, progress=progress)
        except AppError as exc:
            terminal_event = AgentStreamError(
                code=exc.code, message=exc.message, status_code=exc.status_code
            )
        except Exception as exc:
            logger.error("Agent stream failed ({})", type(exc).__name__)
            terminal_event = AgentStreamError(
                code="CHAT_UNAVAILABLE", message="本机 Codex 无法处理该会话。", status_code=503
            )
        else:
            terminal_event = AgentStreamCompleted(conversation_id=reply.conversation_id)
        await queue.put(terminal_event)

    task = asyncio.create_task(produce_events())
    try:
        yield queue
    finally:
        # 请求生命周期覆盖 HTTP 发送阶段，断开时中断 Codex 并释放发送锁。
        if not task.done():
            task.cancel()
        with CancelScope(shield=True):
            await asyncio.gather(task, return_exceptions=True)


@router.post("/agent/messages/stream", response_description="逐行返回 JSON，直到完成或失败。")
async def stream_agent_message(
    events: Annotated[asyncio.Queue[AgentStreamEvent], Depends(agent_stream_events)],
) -> AsyncIterator[AgentStreamEvent]:
    while True:
        event = await events.get()
        yield event
        if isinstance(event, (AgentStreamCompleted, AgentStreamError)):
            return


@router.post(
    "/agent/tasks",
    response_model=AgentTaskSnapshot,
    status_code=202,
    responses={200: {"model": AgentTaskSnapshot, "description": "读取同一提交的原任务。"}},
)
async def submit_agent_task(
    payload: AgentTaskSubmission, response: Response, tasks: AgentTaskServiceDep
) -> AgentTaskSnapshot:
    task, created = await tasks.submit(payload)
    if not created:
        response.status_code = 200
    return task


@router.get("/agent/tasks", response_model=AgentTaskPage)
async def list_agent_tasks(
    tasks: AgentTaskServiceDep,
    task_scope_id: Annotated[TaskScopeId | None, Query()] = None,
    client_request_id: UUID | None = None,
    conversation_id: UUID | None = None,
    active: bool | None = None,
    cursor: UUID | None = None,
) -> AgentTaskPage:
    if (task_scope_id is None and client_request_id is not None) or (
        client_request_id is not None
        and any(option is not None for option in (conversation_id, active, cursor))
    ):
        raise AppError("AGENT_TASK_QUERY_INVALID", "精确回查需要原范围和请求 ID。", 400)
    return await tasks.list(task_scope_id, client_request_id, conversation_id, active, cursor)


@router.get("/agent/tasks/{task_id}", response_model=AgentTaskSnapshot)
async def get_agent_task(task_id: UUID, tasks: AgentTaskServiceDep) -> AgentTaskSnapshot:
    return await tasks.get(task_id)


async def task_event_subscription(
    tasks: AgentTaskServiceDep, task_id: UUID, after_seq: Annotated[int, Query(ge=0)] = 0
) -> AsyncIterator[AsyncIterator[AgentTaskEvent]]:
    async with tasks.subscription(task_id, after_seq) as events:
        yield events


@router.get("/agent/tasks/{task_id}/events", response_description="逐行返回任务状态与预览。")
async def stream_agent_task(
    response: Response,
    events: Annotated[AsyncIterator[AgentTaskEvent], Depends(task_event_subscription)],
) -> AsyncIterator[AgentTaskEvent]:
    response.headers["Cache-Control"] = "no-store"
    async for event in events:
        yield event


@router.post(
    "/agent/tasks/{task_id}/cancel",
    response_model=AgentTaskSnapshot,
    responses={202: {"model": AgentTaskSnapshot, "description": "已受理取消，等待 Codex 终态。"}},
)
async def cancel_agent_task(
    task_id: UUID, response: Response, tasks: AgentTaskServiceDep
) -> AgentTaskSnapshot:
    task = await tasks.cancel(task_id)
    if task.status in ACTIVE_TASK_STATUSES:
        response.status_code = 202
    return task
