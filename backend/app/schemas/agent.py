from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    harness: Literal["codex"] | None


class AgentConnection(AgentSelection):
    project_directory: str
    task_scope_id: str | None = None
    task_submission_enabled: bool = False


class AgentConversation(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class AgentConversationPage(BaseModel):
    conversations: list[AgentConversation]
    next_cursor: str | None


class AgentMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str


class AgentConversationHistory(BaseModel):
    conversation: AgentConversation
    messages: list[AgentMessage]
    next_cursor: str | None
    last_turn_status: Literal["completed", "interrupted", "failed", "inProgress"] | None = None


class AgentStreamMessage(BaseModel):
    type: Literal["message"] = "message"
    message: AgentMessage


class AgentStreamDelta(BaseModel):
    type: Literal["delta"] = "delta"
    message_id: str
    text: str


class AgentStreamCompleted(BaseModel):
    type: Literal["completed"] = "completed"
    conversation_id: UUID


class AgentStreamError(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str
    status_code: int


AgentStreamEvent = Annotated[
    AgentStreamMessage | AgentStreamDelta | AgentStreamCompleted | AgentStreamError,
    Field(discriminator="type"),
]
