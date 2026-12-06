"""项目会话所需的本机 Agent 接口。"""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal, Protocol

from app.schemas.agent import AgentMessage, AgentStreamDelta, AgentStreamMessage

PublishAgentEvent = Callable[[AgentStreamMessage | AgentStreamDelta], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class AgentSession:
    id: str
    title: str
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class AgentSessionPage:
    sessions: list[AgentSession]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class AgentHistory:
    session: AgentSession
    messages: list[AgentMessage]
    next_cursor: str | None
    last_turn_status: str | None


@dataclass(frozen=True, slots=True)
class AgentReply:
    session_id: str
    reply: str


@dataclass(frozen=True, slots=True)
class AgentTurnResult:
    status: Literal["completed", "failed", "interrupted"]
    reply: str = ""


class LegacyAgentProgress(Protocol):
    scope_id: str

    async def before_send(self, session_id: str) -> str: ...
    async def started(self, turn_id: str) -> None: ...
    def finished(self) -> None: ...


class PreparedAgentTask(Protocol):
    session_id: str

    async def verify_scope(self, scope_id: str) -> None: ...
    async def start(self, message: str, submission_id: str) -> str: ...
    async def observe(self, turn_id: str, publish: PublishAgentEvent) -> AgentTurnResult: ...
    async def interrupt(self, turn_id: str) -> None: ...


class AgentHarness(Protocol):
    """以调用方指定的项目目录为范围，操作本机持久会话。"""

    async def list_sessions(
        self,
        *,
        project_directory: Path,
        cursor: str | None,
        limit: int,
    ) -> AgentSessionPage:
        """分页列出项目范围内的持久会话。"""
        ...

    async def read_history(
        self,
        *,
        project_directory: Path,
        session_id: str,
        cursor: str | None,
        limit: int,
    ) -> AgentHistory:
        """核对会话归属后分页读取可见消息。"""
        ...

    async def send(
        self,
        *,
        project_directory: Path,
        session_id: str | None,
        message: str,
        publish: PublishAgentEvent | None = None,
        progress: LegacyAgentProgress | None = None,
    ) -> AgentReply:
        """新建或核对并恢复会话，调用取消时中断当前回合。"""
        ...

    async def task_scope(self, project_directory: Path) -> str | None:
        """Return an opaque identity only for a verified runtime account scope."""
        ...

    def prepare_task(
        self, project_directory: Path, scope_id: str, session_id: str | None
    ) -> AbstractAsyncContextManager[PreparedAgentTask]:
        """Prepare a new or already bound native session without sending input."""
        ...

    async def task_turn_settled(
        self,
        project_directory: Path,
        scope_id: str,
        session_id: str,
        turn_id: str | None,
        submission_id: str | None,
    ) -> bool:
        """Read durable evidence of settlement without starting or resuming a turn."""
        ...
