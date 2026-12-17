"""持有单个临时 Codex 对话，按网页消息惰性启动本机进程。"""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from app.errors import AppError, DependencyUnavailable, StateConflict
from app.infrastructure.agents.codex import TURN_TIMEOUT_SECONDS
from app.infrastructure.agents.temporary import TemporaryCodex
from app.schemas.chat import ChatMessage, ChatReply

MAX_TURNS = 30


@dataclass
class Conversation:
    id: UUID
    turns: int = 0


class ChatService:
    def __init__(self, codex_home: Path) -> None:
        self._adapter = TemporaryCodex(codex_home)
        self._lock = asyncio.Lock()
        self._conversation: Conversation | None = None

    async def close(self) -> None:
        self._conversation = None
        await self._adapter.close()

    async def send(self, payload: ChatMessage) -> ChatReply:
        if self._lock.locked():
            raise StateConflict("CHAT_BUSY", "Codex 正在处理上一条消息，请稍后再试。")
        async with self._lock:
            conversation = self._conversation
            if payload.conversation_id is not None:
                if conversation is None or conversation.id != payload.conversation_id:
                    raise StateConflict("CHAT_EXPIRED", "会话已结束，请新建对话。")
                if conversation.turns >= MAX_TURNS:
                    raise StateConflict("CHAT_LIMIT", "当前会话已达到轮数上限，请新建对话。")
            try:
                async with asyncio.timeout(TURN_TIMEOUT_SECONDS):
                    new = payload.conversation_id is None or conversation is None
                    reply = await self._adapter.reply(payload.message, new=new)
                    if new or conversation is None:
                        conversation = Conversation(uuid4())
                        self._conversation = conversation
                    conversation.turns += 1
                    return ChatReply(
                        conversation_id=conversation.id,
                        reply=reply,
                    )
            except TimeoutError as exc:
                await self.close()
                raise DependencyUnavailable(
                    "CHAT_TIMEOUT", "Codex 回复超时，请新建对话后重试。"
                ) from exc
            except AppError, asyncio.CancelledError:
                await self.close()
                raise
