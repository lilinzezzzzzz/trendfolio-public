"""通过本机 Codex App Server 读取和运行项目会话。"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps
from pathlib import Path
from shutil import which
from uuid import UUID

from openai_codex import (
    ApprovalMode,
    AsyncCodex,
    AsyncThread,
    AsyncTurnHandle,
    CodexConfig,
    TurnResult,
)
from openai_codex.async_client import AsyncCodexClient
from openai_codex.errors import CodexError, CodexRpcError, JsonRpcError
from openai_codex.generated.v2_all import (
    ActivePermissionProfile,
    AgentMessageDeltaNotification,
    AgentMessageThreadItem,
    AskForApproval,
    AskForApprovalValue,
    ItemCompletedNotification,
    ItemStartedNotification,
    MessagePhase,
    ReadOnlySandboxPolicy,
    SandboxPolicy,
    TextUserInput,
    Thread,
    ThreadReadResponse,
    TurnCompletedNotification,
    UserMessageThreadItem,
)
from openai_codex.models import InitializeResponse, Notification
from openai_codex.types import ThreadListResponse, TurnStatus
from pydantic import BaseModel, Field, ValidationError
from tomlkit import inline_table

from app.errors import AppError, DependencyUnavailable, ResourceNotFound, StateConflict
from app.infrastructure.agents.protocol import (
    AgentHarness,
    AgentHistory,
    AgentReply,
    AgentSession,
    AgentSessionPage,
    AgentTurnResult,
    DirectSendProgress,
    PublishAgentEvent,
)
from app.schemas.agent import AgentMessage, AgentStreamDelta, AgentStreamMessage

TURN_TIMEOUT_SECONDS = 75
HISTORY_SCAN_LIMIT = 4
TASK_PERMISSION_PROFILE = ":read-only"
TEXT_ONLY_CODEX_FEATURES = (
    "features.apps=false",
    "features.shell_tool=false",
    "features.shell_snapshot=false",
    "features.view_image=false",
    "features.image_generation=false",
    "features.skill_mcp_dependency_install=false",
    'web_search="disabled"',
)
TEXT_ONLY_CODEX_CONFIG = (
    'default_permissions="trendfolio-chat"',
    'permissions.trendfolio-chat.filesystem={":minimal"="read"}',
    "permissions.trendfolio-chat.network.enabled=false",
    *TEXT_ONLY_CODEX_FEATURES,
)
PROJECT_CHAT_FEATURES = (
    "features.hooks=false",
    "features.goals=false",
    "features.memories=false",
    "features.plugins=false",
    "project_doc_max_bytes=0",
)
PROJECT_CHAT_CONFIG = (*TEXT_ONLY_CODEX_CONFIG, *PROJECT_CHAT_FEATURES)
TASK_CHAT_CONFIG = (
    f'default_permissions="{TASK_PERMISSION_PROFILE}"',
    *TEXT_ONLY_CODEX_FEATURES,
    *PROJECT_CHAT_FEATURES,
    "features.multi_agent=false",
    "skills.include_instructions=false",
)


class _HistoryEntry(BaseModel):
    turn_id: str | None = Field(default=None, alias="turnId")
    item: dict[str, object]


class _HistoryPage(BaseModel):
    data: list[_HistoryEntry]
    next_cursor: str | None = Field(alias="nextCursor")


class _TurnSummary(BaseModel):
    id: str = ""
    status: TurnStatus
    completed_at: int | None = Field(default=None, alias="completedAt")


class _RecentTurns(BaseModel):
    data: list[_TurnSummary]


class _CodexConfiguration(BaseModel):
    mcp_servers: dict[str, object] = Field(default_factory=dict)


class _ConfigurationResponse(BaseModel):
    config: _CodexConfiguration


class _TaskThreadResponse(BaseModel):
    thread: Thread
    approval_policy: AskForApproval = Field(alias="approvalPolicy")
    sandbox: SandboxPolicy
    active_profile: ActivePermissionProfile | None = Field(
        default=None, alias="activePermissionProfile"
    )


async def _start_direct_turn(
    thread: AsyncThread, message: str, progress: DirectSendProgress
) -> AsyncTurnHandle:
    try:
        submission_id = await progress.before_send(thread.id)
    except Exception, asyncio.CancelledError:
        progress.finished()
        raise

    # The pinned SDK hides clientUserMessageId on AsyncThread.turn. Use its
    # same start/notification path so the existing stream and reply semantics apply.
    codex = thread._codex
    try:
        response, subscription = await codex._client._start_turn(
            thread.id,
            [{"type": "text", "text": message}],
            params={"clientUserMessageId": submission_id},
            for_handle=True,
        )
    except JsonRpcError as exc:
        if exc.code in (-32601, -32602) or _is_writer_conflict(exc):
            progress.finished()
        raise
    return AsyncTurnHandle(codex, thread.id, response.turn.id, _subscription=subscription)


@asynccontextmanager
async def chat_turn(
    thread: AsyncThread, message: str, progress: DirectSendProgress | None = None
) -> AsyncGenerator[AsyncTurnHandle]:
    turn = (
        await _start_direct_turn(thread, message, progress)
        if progress is not None
        else await thread.turn(message)
    )
    try:
        if progress is not None:
            await progress.started(turn.id)
        yield turn
    except asyncio.CancelledError:
        try:
            async with asyncio.timeout(2):
                await turn.interrupt()
        except CodexError, OSError, TimeoutError:
            pass
        raise


async def run_chat_turn(
    thread: AsyncThread, message: str, progress: DirectSendProgress | None = None
) -> TurnResult:
    async with chat_turn(thread, message, progress) as turn:
        result = await turn.run()
        if progress is not None:
            progress.finished()
        return result


async def _stream_turn(
    thread: AsyncThread,
    message: str,
    publish: PublishAgentEvent,
    progress: DirectSendProgress | None = None,
) -> str:
    try:
        async with chat_turn(thread, message, progress) as turn, aclosing(turn.stream()) as stream:
            result = await _observe_turn(stream, thread.id, turn.id, publish)
            if progress is not None:
                progress.finished()
        if result.status == "completed" and result.reply:
            return result.reply
    except _MissingTerminal:
        pass
    raise DependencyUnavailable("CHAT_FAILED", "Codex 未完成回复，请刷新会话。")


async def _observe_turn(
    stream: AsyncIterator[Notification],
    thread_id: str,
    turn_id: str,
    publish: PublishAgentEvent,
) -> AgentTurnResult:
    streaming_message_ids: set[str] = set()
    final_reply = ""
    fallback_reply = ""
    async for notification in stream:
        payload = notification.payload
        if isinstance(payload, TurnCompletedNotification):
            if payload.thread_id == thread_id and payload.turn.id == turn_id:
                status = payload.turn.status.value
                if status in ("completed", "failed", "interrupted"):
                    return AgentTurnResult(status, final_reply or fallback_reply)
            continue

        if (
            not isinstance(
                payload,
                (
                    ItemStartedNotification,
                    ItemCompletedNotification,
                    AgentMessageDeltaNotification,
                ),
            )
            or payload.thread_id != thread_id
            or payload.turn_id != turn_id
        ):
            continue
        if isinstance(payload, AgentMessageDeltaNotification):
            if payload.item_id in streaming_message_ids and payload.delta:
                await publish(AgentStreamDelta(message_id=payload.item_id, text=payload.delta))
            continue

        item = payload.item.root
        if isinstance(item, AgentMessageThreadItem):
            if item.phase == MessagePhase.commentary:
                continue
            if isinstance(payload, ItemStartedNotification):
                streaming_message_ids.add(item.id)
                continue
            streaming_message_ids.discard(item.id)
            if not item.text:
                continue
            await publish(
                AgentStreamMessage(
                    message=AgentMessage(id=item.id, role="assistant", text=item.text)
                )
            )
            if item.phase == MessagePhase.final_answer:
                final_reply = item.text
            elif item.phase is None:
                fallback_reply = item.text
        elif isinstance(payload, ItemCompletedNotification) and isinstance(
            item, UserMessageThreadItem
        ):
            text = "\n".join(
                part.root.text for part in item.content if isinstance(part.root, TextUserInput)
            )
            if text:
                await publish(
                    AgentStreamMessage(message=AgentMessage(id=item.id, role="user", text=text))
                )

    raise _MissingTerminal("Codex closed the turn without a terminal notification")


class _MissingTerminal(OSError):
    pass


class _TaskAccount(BaseModel):
    type: str


class _TaskWorkspace(BaseModel):
    account_id: str = Field(alias="chatgptAccountId")
    backend_origin: str = Field(alias="backendOrigin")


class _TaskAccountResponse(BaseModel):
    account: _TaskAccount | None = None
    user_id: str | None = Field(default=None, alias="userId")
    workspace: _TaskWorkspace | None = Field(default=None, alias="workspaceRouting")


async def _task_scope(client: AsyncCodexClient, project_directory: Path) -> str | None:
    account = await client.request(
        "account/read", {"refreshToken": False}, response_model=_TaskAccountResponse
    )
    workspace = account.workspace
    if (
        account.account is None
        or account.account.type != "chatgpt"
        or not account.user_id
        or workspace is None
        or not workspace.account_id
        or not workspace.backend_origin
    ):
        return None
    identity = [
        "codex",
        str(project_directory),
        workspace.backend_origin,
        workspace.account_id,
        account.user_id,
    ]
    return sha256(dumps(identity, separators=(",", ":")).encode()).hexdigest()


def _task_busy() -> AppError:
    return StateConflict("CHAT_BUSY", "该会话正在 Codex App 中使用，请结束后重试。")


def _is_writer_conflict(exc: JsonRpcError) -> bool:
    return "already has an active writer" in exc.message or "already active" in exc.message


class _PreparedCodexTask:
    def __init__(self, client: AsyncCodexClient, project: Path, session_id: str) -> None:
        self._client = client
        self._project = project
        self.session_id = session_id

    async def verify_scope(self, scope_id: str) -> None:
        if await _task_scope(self._client, self._project) != scope_id:
            raise StateConflict("AGENT_TASK_SCOPE_CHANGED", "Codex 账号或工作区已切换。")

    async def start(self, message: str, submission_id: str) -> str:
        try:
            response = await self._client.turn_start(
                self.session_id,
                message,
                params={
                    "clientUserMessageId": submission_id,
                    "approvalPolicy": "never",
                    "permissions": TASK_PERMISSION_PROFILE,
                    # Drop local execution for this turn while keeping a portable thread profile.
                    "environments": [],
                },
            )
        except JsonRpcError as exc:
            if _is_writer_conflict(exc):
                raise _task_busy() from None
            # 这两种协议拒绝发生在转发正文前。其他回执可能晚于副作用。
            if exc.code in (-32601, -32602):
                raise DependencyUnavailable("CHAT_FAILED", "Codex 拒绝了本次发送。") from None
            raise
        return response.turn.id

    async def observe(self, turn_id: str, publish: PublishAgentEvent) -> AgentTurnResult:
        async def notifications() -> AsyncIterator[Notification]:
            while True:
                yield await self._client.next_turn_notification(turn_id)

        try:
            async with aclosing(notifications()) as stream:
                return await _observe_turn(stream, self.session_id, turn_id, publish)
        finally:
            self._client.unregister_turn_notifications(turn_id)

    async def interrupt(self, turn_id: str) -> None:
        # turn/start can reply before the turn becomes interruptible.
        for delay in (0.1, 0.25, 0.5, 1.0):
            try:
                await self._client.turn_interrupt(self.session_id, turn_id)
                return
            except JsonRpcError as exc:
                if exc.code != -32600 or "no active turn to interrupt" not in exc.message:
                    raise
            await asyncio.sleep(delay)
        await self._client.turn_interrupt(self.session_id, turn_id)


class CodexHarness(AgentHarness):
    def __init__(self, task_runtime_version: str | None = None) -> None:
        self._task_runtime_version = task_runtime_version

    @staticmethod
    def _runtime_version(metadata: InitializeResponse) -> str | None:
        reported = metadata.serverInfo.version if metadata.serverInfo else None
        if not reported:
            _, _, reported = (metadata.userAgent or "").partition("/")
        parts = reported.split()
        return parts[0] if parts else None

    @asynccontextmanager
    async def _task_client(self, config: CodexConfig) -> AsyncGenerator[AsyncCodexClient]:
        if not self._task_runtime_version or config.codex_bin is None:
            raise DependencyUnavailable("AGENT_TASK_UNAVAILABLE", "本机 Codex 任务入口尚未启用。")
        async with AsyncCodexClient(config) as client:
            async with asyncio.timeout(8):
                metadata = await client.initialize()
            if self._runtime_version(metadata) != self._task_runtime_version:
                raise DependencyUnavailable(
                    "AGENT_TASK_UNAVAILABLE", "本机 Codex 版本尚未通过任务验收。"
                )
            yield client

    async def task_scope(self, project_directory: Path) -> str | None:
        if not self._task_runtime_version:
            return None
        try:
            async with (
                asyncio.timeout(8),
                self._task_client(self._codex_configuration(project_directory)) as client,
            ):
                return await _task_scope(client, project_directory)
        except AppError, CodexError, OSError, TimeoutError, ValidationError:
            return None

    @asynccontextmanager
    async def prepare_task(
        self, project_directory: Path, scope_id: str, session_id: str | None
    ) -> AsyncGenerator[_PreparedCodexTask]:
        async with asyncio.timeout(8), self._read_client(project_directory) as reader:
            runtime = await reader.request(
                "config/read",
                {"cwd": str(project_directory), "includeLayers": False},
                response_model=_ConfigurationResponse,
            )
        config = self._project_chat_configuration(project_directory, runtime, task=True)
        async with self._task_client(config) as client:
            prepared = _PreparedCodexTask(client, project_directory, session_id or "")
            async with asyncio.timeout(8):
                await prepared.verify_scope(scope_id)
                params = {
                    "cwd": str(project_directory),
                    "approvalPolicy": "never",
                    "permissions": TASK_PERMISSION_PROFILE,
                }
                try:
                    if session_id is None:
                        response = await client.request(
                            "thread/start",
                            {**params, "ephemeral": False},
                            response_model=_TaskThreadResponse,
                        )
                    else:
                        current = await client.request(
                            "thread/read",
                            {"threadId": session_id},
                            response_model=ThreadReadResponse,
                        )
                        if self._summary(current.thread, project_directory) is None:
                            raise ResourceNotFound(
                                "AGENT_CHAT_NOT_FOUND", "当前项目中找不到这条会话。"
                            )
                        if current.thread.status.root.type == "active":
                            raise _task_busy()
                        response = await client.request(
                            "thread/resume",
                            {**params, "threadId": session_id, "excludeTurns": True},
                            response_model=_TaskThreadResponse,
                        )
                except JsonRpcError as exc:
                    if _is_writer_conflict(exc):
                        raise _task_busy() from None
                    raise StateConflict(
                        "AGENT_TASK_SESSION_UNAVAILABLE", "Codex 无法准备该原生会话。"
                    ) from None
                thread = response.thread
                if self._summary(thread, project_directory) is None or (
                    session_id is not None and thread.id != session_id
                ):
                    raise ResourceNotFound("AGENT_CHAT_NOT_FOUND", "当前项目中找不到这条会话。")
                if thread.model_provider != "openai":
                    raise StateConflict(
                        "AGENT_TASK_SESSION_UNAVAILABLE", "任务需要同一 Codex 登录提供方。"
                    )
                if thread.status.root.type != "idle":
                    raise _task_busy()
                sandbox = response.sandbox.root
                if (
                    response.active_profile is None
                    or response.active_profile.id != TASK_PERMISSION_PROFILE
                    or response.approval_policy.root != AskForApprovalValue.never
                    or not isinstance(sandbox, ReadOnlySandboxPolicy)
                    or sandbox.network_access is not False
                ):
                    raise StateConflict(
                        "AGENT_TASK_SESSION_UNAVAILABLE", "Codex 未应用任务所需的只读权限。"
                    )
                prepared.session_id = thread.id
            yield prepared

    async def task_turn_settled(
        self,
        project_directory: Path,
        scope_id: str,
        session_id: str,
        turn_id: str | None,
        submission_id: str | None,
    ) -> bool:
        async with (
            asyncio.timeout(8),
            self._task_client(self._codex_configuration(project_directory)) as client,
        ):
            if await _task_scope(client, project_directory) != scope_id:
                return False
            if submission_id is not None:
                turn_id = await self._find_submitted_turn(
                    client, session_id, turn_id, submission_id
                )
            if turn_id is None:
                return False
            page = await client.request(
                "thread/turns/list",
                {
                    "threadId": session_id,
                    "limit": 100,
                    "sortDirection": "desc",
                    "itemsView": "notLoaded",
                },
                response_model=_RecentTurns,
            )
            return any(
                turn.id == turn_id
                and turn.status != TurnStatus.in_progress
                and turn.completed_at is not None
                for turn in page.data
            )

    @staticmethod
    async def _find_submitted_turn(
        client: AsyncCodexClient, session_id: str, turn_id: str | None, submission_id: str
    ) -> str | None:
        cursor = None
        for _ in range(HISTORY_SCAN_LIMIT):
            page = await client.request(
                "thread/items/list",
                {
                    "threadId": session_id,
                    "turnId": turn_id,
                    "cursor": cursor,
                    "limit": 100,
                    "sortDirection": "desc",
                },
                response_model=_HistoryPage,
            )
            for entry in page.data:
                if (
                    entry.item.get("type") == "userMessage"
                    and entry.item.get("clientId") == submission_id
                ):
                    return entry.turn_id
            if not page.next_cursor or page.next_cursor == cursor:
                return None
            cursor = page.next_cursor
        return None

    @asynccontextmanager
    async def _read_client(self, project_directory: Path) -> AsyncGenerator[AsyncCodexClient]:
        try:
            async with asyncio.timeout(8):
                async with AsyncCodexClient(self._codex_configuration(project_directory)) as codex:
                    await codex.initialize()
                    yield codex
        except CodexError, OSError, TimeoutError, ValidationError:
            raise DependencyUnavailable("AGENT_UNAVAILABLE", "无法读取本机 Codex 会话。") from None

    @staticmethod
    def _codex_configuration(
        project_directory: Path,
        overrides: tuple[str, ...] = (),
        *,
        experimental_api: bool = False,
    ) -> CodexConfig:
        return CodexConfig(
            codex_bin=which("codex"),
            cwd=str(project_directory),
            client_name="trendfolio",
            client_title="Trendfolio",
            experimental_api=experimental_api,
            config_overrides=overrides,
        )

    @staticmethod
    async def _list(
        codex: AsyncCodexClient,
        project_directory: Path,
        cursor: str | None,
        limit: int,
    ) -> ThreadListResponse:
        return await codex.request(
            "thread/list",
            {
                "cwd": str(project_directory),
                "currentAccountOnly": True,
                "sourceKinds": ["cli", "vscode", "exec", "appServer", "unknown"],
                "modelProviders": [],
                "sortKey": "updated_at",
                "limit": limit,
                "cursor": cursor,
                "useStateDbOnly": True,
            },
            response_model=ThreadListResponse,
        )

    @staticmethod
    def _summary(thread: Thread, project_directory: Path) -> AgentSession | None:
        if thread.ephemeral or Path(thread.cwd.root) != project_directory:
            return None
        title = thread.name
        if not title:
            preview = " ".join(thread.preview.split())
            title = preview if len(preview) <= 48 else f"{preview[:47].rstrip()}…"
        try:
            return AgentSession(
                id=str(UUID(thread.id)),
                title=title or "未命名会话",
                updated_at=datetime.fromtimestamp(thread.updated_at, UTC),
            )
        except ValueError, OverflowError, OSError:
            return None

    async def list_sessions(
        self,
        *,
        project_directory: Path,
        cursor: str | None,
        limit: int,
    ) -> AgentSessionPage:
        async with self._read_client(project_directory) as codex:
            page = await self._list(codex, project_directory, cursor, limit)
        rows = []
        for thread in page.data:
            if (summary := self._summary(thread, project_directory)) is not None:
                rows.append(summary)
        return AgentSessionPage(sessions=rows, next_cursor=page.next_cursor)

    async def _require_session(
        self,
        codex: AsyncCodexClient,
        project_directory: Path,
        session_id: str,
    ) -> AgentSession:
        cursor = None
        seen = set()
        while True:
            page = await self._list(codex, project_directory, cursor, 100)
            for thread in page.data:
                if thread.id == session_id and (
                    summary := self._summary(thread, project_directory)
                ):
                    return summary
            cursor = page.next_cursor
            if cursor is None or cursor in seen:
                raise ResourceNotFound("AGENT_CHAT_NOT_FOUND", "当前项目中找不到这条会话。")
            seen.add(cursor)

    async def read_history(
        self,
        *,
        project_directory: Path,
        session_id: str,
        cursor: str | None,
        limit: int,
    ) -> AgentHistory:
        last_turn_status = None
        messages: list[AgentMessage] = []
        next_cursor = cursor
        seen = {cursor}
        async with self._read_client(project_directory) as codex:
            session = await self._require_session(codex, project_directory, session_id)
            if cursor is None:
                recent = await codex.request(
                    "thread/turns/list",
                    {
                        "threadId": session_id,
                        "sortDirection": "desc",
                        "limit": 1,
                        "itemsView": "notLoaded",
                    },
                    response_model=_RecentTurns,
                )
                if recent.data:
                    latest_turn = recent.data[0]
                    # 独立的读取进程看不到桌面端正在运行的回合，可能把未结束的回合标为中断。
                    if (
                        latest_turn.status != TurnStatus.interrupted
                        or latest_turn.completed_at is not None
                    ):
                        last_turn_status = latest_turn.status.value

            # Codex 按原始事件分页。一整页工具事件也可能夹在可见消息之间。
            for _ in range(HISTORY_SCAN_LIMIT):
                page = await codex.request(
                    "thread/items/list",
                    {
                        "threadId": session_id,
                        "sortDirection": "desc",
                        "limit": limit,
                        "cursor": next_cursor,
                    },
                    response_model=_HistoryPage,
                )
                messages = self._visible_messages(page)
                next_cursor = page.next_cursor if page.next_cursor not in seen else None
                if messages or next_cursor is None:
                    break
                seen.add(next_cursor)

        return AgentHistory(
            session=session,
            messages=messages,
            next_cursor=next_cursor,
            last_turn_status=last_turn_status,
        )

    @staticmethod
    def _visible_messages(page: _HistoryPage) -> list[AgentMessage]:
        messages = []
        for entry in reversed(page.data):
            item = entry.item
            identifier = item.get("id")
            if not isinstance(identifier, str):
                continue
            content = item.get("content")
            if item.get("type") == "userMessage" and isinstance(content, list):
                message = "\n".join(
                    text
                    for part in content
                    if isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(text := part.get("text"), str)
                )
                if message:
                    messages.append(AgentMessage(id=identifier, role="user", text=message))
            if (
                item.get("type") == "agentMessage"
                and item.get("phase") != "commentary"
                and isinstance(message := item.get("text"), str)
                and message
            ):
                messages.append(AgentMessage(id=identifier, role="assistant", text=message))
        return messages

    def _project_chat_configuration(
        self, project_directory: Path, runtime: _ConfigurationResponse, *, task: bool = False
    ) -> CodexConfig:
        cwd = str(project_directory)
        project = inline_table()
        project[cwd] = {"trust_level": "untrusted"}
        mcp = inline_table()
        for name in runtime.config.mcp_servers:
            mcp[name] = {"enabled": False}
        return self._codex_configuration(
            project_directory,
            (
                *(TASK_CHAT_CONFIG if task else PROJECT_CHAT_CONFIG),
                f"projects={project.as_string()}",
                f"mcp_servers={mcp.as_string()}",
            ),
            experimental_api=task,
        )

    async def send(
        self,
        *,
        project_directory: Path,
        session_id: str | None,
        message: str,
        publish: PublishAgentEvent | None = None,
        progress: DirectSendProgress | None = None,
    ) -> AgentReply:
        cwd = str(project_directory)
        async with self._read_client(project_directory) as reader:
            if session_id is not None:
                await self._require_session(reader, project_directory, session_id)
            runtime = await reader.request(
                "config/read",
                {"cwd": cwd, "includeLayers": False},
                response_model=_ConfigurationResponse,
            )

        config = self._project_chat_configuration(project_directory, runtime)
        try:
            async with asyncio.timeout(TURN_TIMEOUT_SECONDS):
                async with AsyncCodex(config) as codex:
                    account = await codex.account(refresh_token=False)
                    if account.requires_openai_auth and account.account is None:
                        raise DependencyUnavailable(
                            "CODEX_LOGIN_REQUIRED", "请先在本机登录 Codex。"
                        )
                    if progress is not None and (
                        self._runtime_version(codex.metadata) != self._task_runtime_version
                        or await _task_scope(codex._client, project_directory) != progress.scope_id
                    ):
                        raise StateConflict(
                            "AGENT_TASK_SCOPE_CHANGED", "无法核对 Codex 版本或账号范围。"
                        )
                    if session_id is None:
                        thread = await codex.thread_start(
                            cwd=cwd,
                            ephemeral=False,
                            approval_mode=ApprovalMode.deny_all,
                        )
                    else:
                        thread = await codex.thread_resume(
                            session_id,
                            cwd=cwd,
                            include_turns=False,
                            approval_mode=ApprovalMode.deny_all,
                        )
                    if publish is not None:
                        reply = await _stream_turn(thread, message, publish, progress)
                    else:
                        result = await run_chat_turn(thread, message, progress)
                        if result.status != TurnStatus.completed or not result.final_response:
                            raise DependencyUnavailable(
                                "CHAT_FAILED", "Codex 未完成回复，请刷新会话。"
                            )
                        reply = result.final_response
                    return AgentReply(session_id=thread.id, reply=reply)
        except TimeoutError:
            raise DependencyUnavailable("CHAT_TIMEOUT", "Codex 回复超时，请刷新会话。") from None
        except CodexRpcError as exc:
            if "already has an active writer" in exc.message or "already active" in exc.message:
                raise StateConflict(
                    "CHAT_BUSY", "该会话正在 Codex App 中使用，请结束后重试。"
                ) from None
            raise DependencyUnavailable("CHAT_UNAVAILABLE", "本机 Codex 无法处理该会话。") from None
        except CodexError, OSError, ValidationError:
            raise DependencyUnavailable("CHAT_UNAVAILABLE", "本机 Codex 无法处理该会话。") from None
