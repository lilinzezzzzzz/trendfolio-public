"""本机 Agent 设置与当前 Trendfolio 项目的网页会话。"""

import asyncio
from pathlib import Path
from uuid import UUID

from anyio import to_thread

from app.errors import DependencyUnavailable, StateConflict
from app.infrastructure.agents.protocol import (
    AgentHarness,
    AgentSession,
    DirectSendProgress,
    PublishAgentEvent,
)
from app.infrastructure.files import FileStorage
from app.schemas.agent import (
    AgentConnection,
    AgentConversation,
    AgentConversationHistory,
    AgentConversationPage,
    AgentSelection,
)
from app.schemas.chat import ChatMessage, ChatReply

PAGE_SIZE = 20
HISTORY_PAGE_SIZE = 50


def _conversation_summary(session: AgentSession) -> AgentConversation:
    return AgentConversation(
        id=UUID(session.id),
        title=session.title,
        updated_at=session.updated_at,
    )


class AgentService:
    def __init__(
        self,
        storage: FileStorage,
        project_directory: Path,
        harness: AgentHarness,
    ) -> None:
        self._storage = storage
        self.project_directory = project_directory.resolve()
        self.harness = harness
        self._settings_file = storage.directory / "agent-connection.json"
        self._send_lock = asyncio.Lock()

    async def connection(self) -> AgentConnection:
        try:
            raw = await to_thread.run_sync(self._storage.read_optional_json, self._settings_file)
            selection = (
                AgentSelection.model_validate(raw)
                if raw is not None
                else AgentSelection(harness=None)
            )
        except OSError, ValueError:
            raise DependencyUnavailable(
                "AGENT_CONFIGURATION_INVALID", "无法读取本地 Agent 设置。"
            ) from None
        return AgentConnection(
            harness=selection.harness, project_directory=str(self.project_directory)
        )

    async def configure(self, selection: AgentSelection) -> AgentConnection:
        try:
            await to_thread.run_sync(
                self._storage.write_json, self._settings_file, selection.model_dump(mode="json")
            )
        except OSError:
            raise DependencyUnavailable(
                "AGENT_CONFIGURATION_UNWRITABLE", "无法保存本地 Agent 设置。"
            ) from None
        return AgentConnection(
            harness=selection.harness, project_directory=str(self.project_directory)
        )

    async def is_enabled(self) -> bool:
        return (await self.connection()).harness is not None

    async def _require_enabled(self) -> None:
        if not await self.is_enabled():
            raise StateConflict("AGENT_NOT_CONFIGURED", "请先在本地设置选择本机 Codex。")

    async def conversations(self, cursor: str | None) -> AgentConversationPage:
        await self._require_enabled()
        page = await self.harness.list_sessions(
            project_directory=self.project_directory,
            cursor=cursor,
            limit=PAGE_SIZE,
        )
        return AgentConversationPage(
            conversations=[_conversation_summary(session) for session in page.sessions],
            next_cursor=page.next_cursor,
        )

    async def history(self, conversation_id: UUID, cursor: str | None) -> AgentConversationHistory:
        await self._require_enabled()
        history = await self.harness.read_history(
            project_directory=self.project_directory,
            session_id=str(conversation_id),
            cursor=cursor,
            limit=HISTORY_PAGE_SIZE,
        )
        return AgentConversationHistory(
            conversation=_conversation_summary(history.session),
            messages=history.messages,
            next_cursor=history.next_cursor,
            last_turn_status=history.last_turn_status,
        )

    async def send(
        self,
        payload: ChatMessage,
        publish: PublishAgentEvent | None = None,
        progress: DirectSendProgress | None = None,
    ) -> ChatReply:
        if self._send_lock.locked():
            raise StateConflict("CHAT_BUSY", "Codex 正在处理上一条消息。")
        async with self._send_lock:
            await self._require_enabled()
            session_id = (
                str(payload.conversation_id) if payload.conversation_id is not None else None
            )
            result = await self.harness.send(
                project_directory=self.project_directory,
                session_id=session_id,
                message=payload.message,
                publish=publish,
                progress=progress,
            )
            return ChatReply(conversation_id=UUID(result.session_id), reply=result.reply)
