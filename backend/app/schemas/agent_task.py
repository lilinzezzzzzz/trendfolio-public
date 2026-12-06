from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.agent import AgentMessage
from app.schemas.chat import ChatMessage

TaskScopeId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
AgentTaskStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "interrupted"]
ACTIVE_TASK_STATUSES = ("queued", "running")


class AgentTaskSubmission(ChatMessage):
    task_scope_id: TaskScopeId
    client_request_id: UUID


class AgentTaskSnapshot(BaseModel):
    task_id: UUID
    task_scope_id: TaskScopeId
    conversation_id: UUID | None
    status: AgentTaskStatus
    cancel_requested: bool
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    last_seq: int


class AgentTaskPage(BaseModel):
    tasks: list[AgentTaskSnapshot]
    next_cursor: UUID | None = None


class AgentTaskStateEvent(BaseModel):
    type: Literal["state"] = "state"
    task: AgentTaskSnapshot
    seq: int


class AgentTaskPreviewEvent(BaseModel):
    type: Literal["preview"] = "preview"
    version: int
    messages: list[AgentMessage]


AgentTaskEvent = Annotated[AgentTaskStateEvent | AgentTaskPreviewEvent, Field(discriminator="type")]
