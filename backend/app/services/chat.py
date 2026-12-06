"""持有单个临时 Codex 对话，按网页消息惰性启动本机进程。"""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, Request
from openai_codex import ApprovalMode, AsyncCodex, AsyncThread, CodexConfig
from openai_codex.errors import CodexError
from openai_codex.types import TurnStatus

from app.errors import AppError
from app.infrastructure.agents.codex import (
    TEXT_ONLY_CODEX_CONFIG,
    TURN_TIMEOUT_SECONDS,
    run_chat_turn,
)
from app.schemas.chat import ChatMessage, ChatReply

MAX_TURNS = 30
CODEX_CONFIG = (
    *TEXT_ONLY_CODEX_CONFIG,
    'cli_auth_credentials_store="file"',
    'history.persistence="none"',
)


@dataclass
class Conversation:
    id: UUID
    thread: AsyncThread
    turns: int = 0


class ChatService:
    def __init__(self, codex_home: Path) -> None:
        self._codex_home = codex_home
        self._lock = asyncio.Lock()
        self._client: AsyncCodex | None = None
        self._workspace: TemporaryDirectory[str] | None = None
        self._conversation: Conversation | None = None

    async def close(self) -> None:
        self._conversation = None
        client, self._client = self._client, None
        workspace, self._workspace = self._workspace, None
        try:
            if client is not None:
                await client.close()
        finally:
            if workspace is not None:
                workspace.cleanup()

    async def _start(self) -> Conversation:
        await self.close()
        self._codex_home.mkdir(mode=0o700, exist_ok=True)
        self._workspace = TemporaryDirectory(prefix="trendfolio-chat-")
        client = AsyncCodex(
            CodexConfig(
                cwd=self._workspace.name,
                client_name="trendfolio",
                client_title="Trendfolio",
                config_overrides=CODEX_CONFIG,
                env={
                    "CODEX_HOME": str(self._codex_home),
                    "CODEX_API_KEY": "",
                    "OPENAI_API_KEY": "",
                },
            ),
        )
        self._client = client
        account = await client.account(refresh_token=False)
        if account.account is None:
            raise AppError("CODEX_LOGIN_REQUIRED", "请先登录 Trendfolio 专用的本地 Codex。", 503)
        thread = await client.thread_start(
            cwd=self._workspace.name,
            ephemeral=True,
            approval_mode=ApprovalMode.deny_all,
            developer_instructions="你是 Trendfolio 的文字对话助手。根据用户提供的内容回答。",
        )
        return Conversation(uuid4(), thread)

    async def send(self, payload: ChatMessage) -> ChatReply:
        if self._lock.locked():
            raise AppError("CHAT_BUSY", "Codex 正在处理上一条消息，请稍后再试。", 409)
        async with self._lock:
            conversation = self._conversation
            if payload.conversation_id is not None:
                if conversation is None or conversation.id != payload.conversation_id:
                    raise AppError("CHAT_EXPIRED", "会话已结束，请新建对话。", 409)
                if conversation.turns >= MAX_TURNS:
                    raise AppError("CHAT_LIMIT", "当前会话已达到轮数上限，请新建对话。", 409)
            try:
                async with asyncio.timeout(TURN_TIMEOUT_SECONDS):
                    if payload.conversation_id is None or conversation is None:
                        conversation = await self._start()
                        self._conversation = conversation
                    result = await run_chat_turn(conversation.thread, payload.message)
                    if result.status != TurnStatus.completed or not result.final_response:
                        raise AppError("CHAT_FAILED", "Codex 未完成回复，请新建对话后重试。", 503)
                    conversation.turns += 1
                    return ChatReply(
                        conversation_id=conversation.id,
                        reply=result.final_response,
                    )
            except TimeoutError as exc:
                await self.close()
                raise AppError("CHAT_TIMEOUT", "Codex 回复超时，请新建对话后重试。", 503) from exc
            except (CodexError, OSError) as exc:
                await self.close()
                raise AppError(
                    "CODEX_UNAVAILABLE", "无法运行本地 Codex，请检查登录后重试。", 503
                ) from exc
            except AppError, asyncio.CancelledError:
                await self.close()
                raise


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
