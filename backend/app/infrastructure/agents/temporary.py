"""隔离本机临时 Codex 会话的工作目录、SDK 与线程生命周期。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from openai_codex import ApprovalMode, AsyncCodex, AsyncThread, CodexConfig
from openai_codex.errors import CodexError
from openai_codex.types import TurnStatus

from app.errors import DependencyUnavailable, StateConflict
from app.infrastructure.agents.codex import TEXT_ONLY_CODEX_CONFIG, run_chat_turn

CODEX_CONFIG = (
    *TEXT_ONLY_CODEX_CONFIG,
    'cli_auth_credentials_store="file"',
    'history.persistence="none"',
)


class TemporaryCodex:
    def __init__(self, codex_home: Path) -> None:
        self._codex_home = codex_home
        self._client: AsyncCodex | None = None
        self._workspace: TemporaryDirectory[str] | None = None
        self._thread: AsyncThread | None = None

    async def close(self) -> None:
        self._thread = None
        client, self._client = self._client, None
        workspace, self._workspace = self._workspace, None
        try:
            if client is not None:
                await client.close()
        finally:
            if workspace is not None:
                workspace.cleanup()

    async def _start(self) -> AsyncThread:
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
            raise DependencyUnavailable(
                "CODEX_LOGIN_REQUIRED", "请先登录 Trendfolio 专用的本地 Codex。"
            )
        thread = await client.thread_start(
            cwd=self._workspace.name,
            ephemeral=True,
            approval_mode=ApprovalMode.deny_all,
            developer_instructions="你是 Trendfolio 的文字对话助手。根据用户提供的内容回答。",
        )
        return thread

    async def reply(self, message: str, *, new: bool) -> str:
        try:
            if new:
                self._thread = await self._start()
            if self._thread is None:
                raise StateConflict("CHAT_EXPIRED", "会话已结束，请新建对话。")
            result = await run_chat_turn(self._thread, message)
            if result.status != TurnStatus.completed or not result.final_response:
                raise DependencyUnavailable("CHAT_FAILED", "Codex 未完成回复，请新建对话后重试。")
            return result.final_response
        except TimeoutError:
            raise
        except (CodexError, OSError) as exc:
            raise DependencyUnavailable(
                "CODEX_UNAVAILABLE", "无法运行本地 Codex，请检查登录后重试。"
            ) from exc
