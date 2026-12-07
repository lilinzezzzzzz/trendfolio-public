"""Project Agent task acceptance, execution and read-side subscriptions."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid7

from anyio import CancelScope
from fastapi import Depends, Request
from loguru import logger
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clock import database_time
from app.config import SHANGHAI
from app.domain.target_research import first_forecast_date, research_prompt, validate_forecast
from app.errors import AppError
from app.infrastructure.agents.protocol import (
    AgentTurnResult,
    LegacyAgentProgress,
    PreparedAgentTask,
)
from app.models.agent_task import (
    AgentExecutionSlot,
    AgentSessionBinding,
    AgentTaskEventRecord,
    AgentTaskRecord,
)
from app.schemas.agent import AgentMessage, AgentStreamDelta, AgentStreamMessage
from app.schemas.agent_task import (
    ACTIVE_TASK_STATUSES,
    AgentTaskEvent,
    AgentTaskPage,
    AgentTaskPreviewEvent,
    AgentTaskSnapshot,
    AgentTaskStateEvent,
    AgentTaskStatus,
    AgentTaskSubmission,
)
from app.schemas.target_research import StoredTargetResearch, TargetResearchEvidence
from app.services.agent import AgentService
from app.utils.database import write_transaction

TASK_TIMEOUT = 75
SHUTDOWN_GRACE = 5
INTERRUPT_GRACE = 5
RECHECK_INTERVAL = 15
RETENTION = timedelta(days=30)
SUBSCRIPTION_LIMIT = 8
PREVIEW_CHARS = 32_000
EVENT_PAGE_SIZE = 20
TASK_ERRORS = {
    "AGENT_TASK_DISABLED": "Agent 已停用，任务未发送。",
    "AGENT_TASK_TIMEOUT": "任务等待超时，请查看原生会话确认执行状态。",
    "AGENT_TASK_SCOPE_CHANGED": "Codex 账号或工作区已切换。",
    "AGENT_TASK_SESSION_UNAVAILABLE": "Codex 无法准备该原生会话。",
    "AGENT_CHAT_NOT_FOUND": "当前项目中找不到这条会话。",
    "CHAT_BUSY": "原生会话正在使用。",
    "CHAT_FAILED": "Codex 未生成完整回复，请查看会话历史。",
    "AGENT_TASK_RESTARTED": "服务已重启，请查看原生会话历史。",
    "AGENT_TASK_UNCONFIRMED": "Codex 执行结果尚未确认，请查看原生会话历史。",
    "AGENT_TASK_CANCEL_UNCONFIRMED": "Codex 回合已中断，取消原因尚未确认。",
    "AGENT_TASK_FAILED": "任务执行失败。",
    "TARGET_RESEARCH_DISABLED": "Codex 标的研究已暂停。",
    "TARGET_RESEARCH_STALE": "研究范围、策略或行情已变化，请重新准备材料。",
    "TARGET_RESEARCH_BLOCKED": "冻结材料存在阻塞缺口，请核对行情资料。",
    "TARGET_RESEARCH_TOO_LARGE": "冻结资料超出本次发送上限。",
    "TARGET_RESEARCH_INVALID_RESULT": "回复未通过结构或证据引用校验。",
}


def _snapshot(row: AgentTaskRecord, event: AgentTaskEventRecord | None = None) -> AgentTaskSnapshot:
    state = event if event is not None else row
    return AgentTaskSnapshot(
        task_id=row.id,
        task_scope_id=row.scope_id,
        conversation_id=state.conversation_id,
        status=state.status,
        cancel_requested=state.cancel_requested,
        error_code=state.error_code,
        error_message=TASK_ERRORS.get(state.error_code),
        created_at=row.created_at.replace(tzinfo=UTC),
        updated_at=(event.created_at if event is not None else row.updated_at).replace(tzinfo=UTC),
        last_seq=event.seq if event is not None else row.last_seq,
    )


def _append_state(db: AsyncSession, row: AgentTaskRecord) -> None:
    row.last_seq += 1
    row.updated_at = database_time(datetime.now(UTC))
    db.add(
        AgentTaskEventRecord(
            task_id=row.id,
            seq=row.last_seq,
            status=row.status,
            conversation_id=row.conversation_id,
            cancel_requested=row.cancel_requested,
            error_code=row.error_code,
            created_at=row.updated_at,
        )
    )


def _not_found() -> AppError:
    return AppError("AGENT_TASK_NOT_FOUND", "当前 Codex 范围中找不到该任务。", 404)


def _busy() -> AppError:
    return AppError("CHAT_BUSY", "该项目正在执行上一条消息，或其结果尚未确认。", 409)


@dataclass
class _LiveTask:
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    messages: dict[str, AgentMessage] = field(default_factory=dict)
    version: int = 0

    def publish(self, event: AgentStreamMessage | AgentStreamDelta) -> None:
        if isinstance(event, AgentStreamMessage):
            message = event.message
        else:
            previous = self.messages.get(event.message_id)
            text = previous.text if previous is not None else ""
            if len(text) >= PREVIEW_CHARS:
                return
            message = AgentMessage(id=event.message_id, role="assistant", text=text + event.text)
        self.messages[message.id] = message.model_copy(
            update={"text": message.text[:PREVIEW_CHARS]}
        )

        # 保留最近的可见消息，限制当前任务的累计预览。
        while (
            len(self.messages) > 1
            and sum(len(item.text) for item in self.messages.values()) > PREVIEW_CHARS
        ):
            del self.messages[next(iter(self.messages))]
        while len(self.messages) > 16:
            del self.messages[next(iter(self.messages))]
        self.version += 1


@dataclass(frozen=True, slots=True)
class AgentResearchWork:
    context_version: str
    load_evidence: Callable[[AsyncSession], Awaitable[TargetResearchEvidence]]


class AgentTaskService:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        agent: AgentService,
        *,
        submissions_enabled: bool,
    ) -> None:
        self._sessions = sessions
        self._agent = agent
        self.submissions_enabled = submissions_enabled
        self._harness = agent.harness
        self._project = agent.project_directory
        self._project_key = str(self._project)
        self._write_lock = asyncio.Lock()
        self._scope_checks = asyncio.Semaphore(SUBSCRIPTION_LIMIT)
        self._changed = asyncio.Event()
        self._live: dict[UUID, _LiveTask] = {}
        self._workers: set[asyncio.Task] = set()
        self._admissions: set[asyncio.Task] = set()
        self._maintenance: asyncio.Task[None] | None = None
        self._closing = False
        self._subscriptions = 0
        self._legacy_running = False

    @asynccontextmanager
    async def _write(self) -> AsyncIterator[AsyncSession]:
        async with self._write_lock:
            async with self._sessions() as db, write_transaction(db):
                yield db
        self._notify()

    def _notify(self) -> None:
        changed = self._changed
        self._changed = asyncio.Event()
        changed.set()

    async def connection_scope(self) -> str | None:
        async with self._scope_checks:
            return await self._harness.task_scope(self._project)

    async def _require_scope(self, scope_id: str | None = None) -> str:
        current = await self.connection_scope()
        if current is None or (scope_id is not None and current != scope_id):
            raise AppError("AGENT_TASK_SCOPE_CHANGED", "无法验证原 Codex 账号及工作区。", 409)
        return current

    async def start(self) -> None:
        async with self._sessions() as db:
            slot = await db.get(AgentExecutionSlot, self._project_key)
        if slot is not None:
            async with self._write() as db:
                current = await db.get(AgentExecutionSlot, self._project_key)
                if current is not None:
                    await self._mark_orphan_interrupted(db, current)
                if current is not None and not current.may_have_sent:
                    await db.delete(current)
        self._maintenance = asyncio.create_task(self._maintain())

    @staticmethod
    async def _mark_orphan_interrupted(db: AsyncSession, slot: AgentExecutionSlot) -> None:
        if slot.task_id is None:
            return
        row = await db.get(AgentTaskRecord, slot.task_id)
        if row is not None and row.status in ACTIVE_TASK_STATUSES:
            row.status = "interrupted"
            row.error_code = "AGENT_TASK_RESTARTED"
            _append_state(db, row)

    async def close(self) -> None:
        self._closing = True
        if self._maintenance is not None:
            self._maintenance.cancel()
            await asyncio.gather(self._maintenance, return_exceptions=True)
        while self._admissions:
            await asyncio.gather(*self._admissions, return_exceptions=True)
        for live in self._live.values():
            live.cancel.set()
        if self._workers:
            _, pending = await asyncio.wait(self._workers, timeout=SHUTDOWN_GRACE)
            for worker in pending:
                worker.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    def _track(self, task: asyncio.Task, pending: set[asyncio.Task]) -> None:
        pending.add(task)

        def done(finished: asyncio.Task) -> None:
            pending.discard(finished)
            if not finished.cancelled() and (exc := finished.exception()) is not None:
                if not isinstance(exc, AppError):
                    logger.error("Agent task service failed ({})", type(exc).__name__)

        task.add_done_callback(done)

    async def _maintain(self) -> None:
        prune_at = datetime.min.replace(tzinfo=UTC)
        while True:
            try:
                await self._recheck_slot()
                now = datetime.now(UTC)
                if now >= prune_at:
                    await self._prune(now - RETENTION)
                    prune_at = now + timedelta(hours=1)
            except Exception as exc:
                logger.warning("Agent task maintenance deferred ({})", type(exc).__name__)
            await asyncio.sleep(RECHECK_INTERVAL)

    async def _recheck_slot(self) -> None:
        async with self._sessions() as db:
            slot = await db.get(AgentExecutionSlot, self._project_key)
        if slot is None or self._admissions or self._legacy_running or slot.task_id in self._live:
            return
        if slot.task_id is None and not slot.may_have_sent:
            return
        submission_id = slot.task_id or slot.legacy_submission_id
        if slot.may_have_sent and (
            slot.scope_id is None
            or slot.conversation_id is None
            or (slot.turn_id is None and submission_id is None)
            or not await self._harness.task_turn_settled(
                self._project,
                slot.scope_id,
                str(slot.conversation_id),
                slot.turn_id,
                str(submission_id) if submission_id is not None else None,
            )
        ):
            return
        async with self._write() as db:
            current = await db.get(AgentExecutionSlot, self._project_key)
            if (
                current is not None
                and current.task_id == slot.task_id
                and current.legacy_submission_id == slot.legacy_submission_id
                and current.turn_id == slot.turn_id
                and current.scope_id == slot.scope_id
                and current.conversation_id == slot.conversation_id
                and current.may_have_sent == slot.may_have_sent
                and not (current.task_id is None and self._legacy_running)
            ):
                await self._mark_orphan_interrupted(db, current)
                await db.delete(current)

    async def _prune(self, cutoff: datetime) -> None:
        async with self._sessions() as db:
            ids = (
                select(AgentTaskRecord.id)
                .where(
                    AgentTaskRecord.status.not_in(ACTIVE_TASK_STATUSES),
                    AgentTaskRecord.updated_at < database_time(cutoff),
                    AgentTaskRecord.id.not_in(
                        select(AgentExecutionSlot.task_id).where(
                            AgentExecutionSlot.task_id.is_not(None)
                        )
                    ),
                )
                .order_by(AgentTaskRecord.updated_at)
                .limit(200)
            )
            expired = list(await db.scalars(ids))
        if expired:
            async with self._write() as db:
                await db.execute(
                    delete(AgentTaskEventRecord).where(AgentTaskEventRecord.task_id.in_(expired))
                )
                await db.execute(delete(AgentTaskRecord).where(AgentTaskRecord.id.in_(expired)))

    async def submit(
        self, payload: AgentTaskSubmission, *, research: AgentResearchWork | None = None
    ) -> tuple[AgentTaskSnapshot, bool]:
        # Shield commit and handoff together from cancellation of the HTTP request.
        task = asyncio.create_task(self._admit(payload, research))
        self._track(task, self._admissions)
        return await asyncio.shield(task)

    async def _admit(
        self, payload: AgentTaskSubmission, research: AgentResearchWork | None = None
    ) -> tuple[AgentTaskSnapshot, bool]:
        scope = await self._require_scope(payload.task_scope_id)
        identity = f"{payload.conversation_id}\0{payload.message}"
        if research is not None:
            identity = f"target-research\0{research.context_version}\0{identity}"
        digest = sha256(identity.encode()).hexdigest()
        enabled = await self._agent.is_enabled()
        async with self._write() as db:
            existing = await db.scalar(
                select(AgentTaskRecord).where(
                    AgentTaskRecord.scope_id == scope,
                    AgentTaskRecord.client_request_id == payload.client_request_id,
                )
            )
            if existing is not None:
                if existing.request_digest != digest:
                    raise AppError("AGENT_TASK_REQUEST_CONFLICT", "该请求 ID 已用于不同消息。", 409)
                return _snapshot(existing), False
            if self._closing or not self.submissions_enabled or not enabled:
                raise AppError("AGENT_TASK_DISABLED", TASK_ERRORS["AGENT_TASK_DISABLED"], 409)
            if payload.conversation_id is not None:
                await self._require_binding(db, payload.conversation_id, scope)
            if await db.get(AgentExecutionSlot, self._project_key) is not None:
                raise _busy()
            if research is not None:
                research_prompt(await research.load_evidence(db))
            row = AgentTaskRecord(
                id=uuid7(),
                project=self._project_key,
                harness="codex",
                scope_id=scope,
                client_request_id=payload.client_request_id,
                request_digest=digest,
                conversation_id=payload.conversation_id,
                status="queued",
                cancel_requested=False,
                created_at=database_time(datetime.now(UTC)),
                last_seq=0,
            )
            db.add(row)
            db.add(
                AgentExecutionSlot(
                    project=self._project_key,
                    harness="codex",
                    scope_id=scope,
                    task_id=row.id,
                    conversation_id=payload.conversation_id,
                    may_have_sent=False,
                )
            )
            _append_state(db, row)
            snapshot = _snapshot(row)
        live = _LiveTask()
        self._live[row.id] = live
        worker = asyncio.create_task(self._execute(row.id, scope, payload, live, research))
        self._track(worker, self._workers)
        return snapshot, True

    async def _require_binding(self, db: AsyncSession, conversation_id: UUID, scope: str) -> None:
        binding = await db.get(AgentSessionBinding, (self._project_key, "codex", conversation_id))
        if binding is None or binding.scope_id != scope:
            raise AppError(
                "AGENT_TASK_SESSION_UNVERIFIED", "无法证明该原生会话属于当前 Codex 账号。", 409
            )

    async def _claim(self, task_id: UUID, scope: str, conversation_id: UUID | None) -> bool:
        async with self._write() as db:
            row = await db.get(AgentTaskRecord, task_id)
            if row.status != "queued":
                return False
            if conversation_id is not None:
                await self._require_binding(db, conversation_id, scope)
            row.status = "running"
            _append_state(db, row)
            return True

    async def _bind(self, task_id: UUID, scope: str, conversation_id: UUID) -> bool:
        async with self._write() as db:
            row = await db.get(AgentTaskRecord, task_id)
            slot = await db.get(AgentExecutionSlot, self._project_key)
            key = (self._project_key, "codex", conversation_id)
            binding = await db.get(AgentSessionBinding, key)
            if binding is None and row.conversation_id is None:
                db.add(
                    AgentSessionBinding(
                        project=self._project_key,
                        harness="codex",
                        conversation_id=conversation_id,
                        scope_id=scope,
                    )
                )
            else:
                await self._require_binding(db, conversation_id, scope)
            if row.conversation_id != conversation_id:
                row.conversation_id = conversation_id
                slot.conversation_id = conversation_id
                _append_state(db, row)
            return not row.cancel_requested

    async def _allow_send(
        self, task_id: UUID, payload: AgentTaskSubmission, research: AgentResearchWork | None
    ) -> tuple[str, TargetResearchEvidence | None] | None:
        async with self._write() as db:
            row = await db.get(AgentTaskRecord, task_id)
            if row.cancel_requested or self._closing:
                return None
            evidence = await research.load_evidence(db) if research is not None else None
            message = research_prompt(evidence) if evidence is not None else payload.message
            slot = await db.get(AgentExecutionSlot, self._project_key)
            slot.may_have_sent = True
        return message, evidence

    async def _save_turn(self, turn_id: str) -> None:
        async with self._write() as db:
            slot = await db.get(AgentExecutionSlot, self._project_key)
            slot.turn_id = turn_id

    async def _finish(
        self,
        task_id: UUID,
        status: AgentTaskStatus,
        error_code: str | None,
        *,
        release: bool,
        research_result: StoredTargetResearch | None = None,
    ) -> None:
        async with self._write() as db:
            row = await db.get(AgentTaskRecord, task_id)
            if row.status not in ACTIVE_TASK_STATUSES:
                return
            row.status = status
            row.error_code = error_code
            if research_result is not None:
                row.research_result = research_result.model_dump(mode="json")
            _append_state(db, row)
            if release:
                slot = await db.get(AgentExecutionSlot, self._project_key)
                if slot is not None and slot.task_id == task_id:
                    await db.delete(slot)

    async def _execute(
        self,
        task_id: UUID,
        scope: str,
        payload: AgentTaskSubmission,
        live: _LiveTask,
        research: AgentResearchWork | None,
    ) -> None:
        status: AgentTaskStatus = "cancelled"
        error: str | None = None
        may_have_sent = False
        terminal: AgentTurnResult | None = None
        research_result = None
        resources_closed = False
        try:
            if not await self._claim(task_id, scope, payload.conversation_id):
                return
            if not await self._agent.is_enabled():
                raise AppError("AGENT_TASK_DISABLED", TASK_ERRORS["AGENT_TASK_DISABLED"], 409)
            if self._closing or live.cancel.is_set():
                return
            session_id = str(payload.conversation_id) if payload.conversation_id else None
            async with (
                asyncio.timeout(TASK_TIMEOUT),
                self._harness.prepare_task(self._project, scope, session_id) as prepared,
            ):
                bound = await self._bind(task_id, scope, UUID(prepared.session_id))
                if not bound or live.cancel.is_set():
                    return
                await self._require_scope(scope)
                await prepared.verify_scope(scope)
                if not await self._agent.is_enabled():
                    raise AppError("AGENT_TASK_DISABLED", TASK_ERRORS["AGENT_TASK_DISABLED"], 409)
                outbound = await self._allow_send(task_id, payload, research)
                if outbound is None:
                    return
                message, evidence = outbound
                if live.cancel.is_set() or self._closing:
                    return
                if evidence is not None and evidence.forecast_sessions[0] < first_forecast_date(
                    datetime.now(SHANGHAI)
                ):
                    raise AppError("TARGET_RESEARCH_STALE", "预测期限已变化，请重新准备材料。", 409)
                may_have_sent = True
                try:
                    turn_id = await prepared.start(message, str(task_id))
                except AppError as exc:
                    if exc.code in ("CHAT_BUSY", "CHAT_FAILED"):
                        may_have_sent = False
                    raise
                await self._save_turn(turn_id)
                terminal, interrupt_acknowledged = await self._observe(
                    prepared, turn_id, live, publish_preview=research is None
                )
            resources_closed = True
            if terminal.status == "completed" and terminal.reply:
                if evidence is None:
                    status = "succeeded"
                else:
                    try:
                        forecast = validate_forecast(terminal.reply, evidence)
                    except AppError as exc:
                        status, error = "failed", exc.code
                    else:
                        status = "succeeded"
                        research_result = StoredTargetResearch(
                            context_version=evidence.context_version,
                            evidence_version=evidence.evidence_version,
                            forecast=forecast,
                        )
            elif terminal.status == "interrupted" and live.cancel.is_set():
                if interrupt_acknowledged:
                    status = "cancelled"
                else:
                    status, error = "interrupted", "AGENT_TASK_CANCEL_UNCONFIRMED"
            else:
                status, error = "failed", "CHAT_FAILED"
        except asyncio.CancelledError:
            status, error = (
                "interrupted",
                "AGENT_TASK_UNCONFIRMED" if may_have_sent else "AGENT_TASK_RESTARTED",
            )
        except Exception as exc:
            if research is not None and isinstance(exc, TimeoutError):
                status, error = (
                    "interrupted" if may_have_sent else "failed",
                    "AGENT_TASK_TIMEOUT",
                )
            elif may_have_sent:
                status, error = "interrupted", "AGENT_TASK_UNCONFIRMED"
            elif isinstance(exc, AppError):
                status, error = (
                    "failed",
                    exc.code if exc.code in TASK_ERRORS else "AGENT_TASK_FAILED",
                )
            else:
                status, error = "failed", "AGENT_TASK_FAILED"
            if not isinstance(exc, AppError):
                logger.warning("Agent execution ended ({})", type(exc).__name__)
        finally:
            try:
                await self._finish(
                    task_id,
                    status,
                    error,
                    release=not may_have_sent or resources_closed,
                    research_result=research_result,
                )
            finally:
                self._live.pop(task_id, None)
                self._notify()

    async def _observe(
        self,
        prepared: PreparedAgentTask,
        turn_id: str,
        live: _LiveTask,
        *,
        publish_preview: bool,
    ) -> tuple[AgentTurnResult, bool]:
        async def publish(event: AgentStreamMessage | AgentStreamDelta) -> None:
            if publish_preview:
                live.publish(event)
                self._notify()

        async def interrupt() -> bool:
            try:
                async with asyncio.timeout(INTERRUPT_GRACE):
                    await prepared.interrupt(turn_id)
            except Exception as exc:
                logger.warning("Agent interrupt not acknowledged ({})", type(exc).__name__)
                return False
            return True

        observe = asyncio.create_task(prepared.observe(turn_id, publish))
        cancel = asyncio.create_task(live.cancel.wait())
        interrupt_request: asyncio.Task[bool] | None = None
        try:
            await asyncio.wait((observe, cancel), return_when=asyncio.FIRST_COMPLETED)
            if observe.done():
                return observe.result(), False
            interrupt_request = asyncio.create_task(interrupt())
            async with asyncio.timeout(INTERRUPT_GRACE):
                result = await observe
            if result.status == "interrupted":
                return result, await interrupt_request
            return result, False
        finally:
            pending = [work for work in (observe, cancel, interrupt_request) if work is not None]
            for work in pending:
                if not work.done():
                    work.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

    async def _get_authorized(self, db: AsyncSession, task_id: UUID, scope: str) -> AgentTaskRecord:
        row = await db.get(AgentTaskRecord, task_id)
        if row is None or row.scope_id != scope:
            raise _not_found()
        return row

    async def get(self, task_id: UUID) -> AgentTaskSnapshot:
        scope = await self._require_scope()
        async with self._sessions() as db:
            return _snapshot(await self._get_authorized(db, task_id, scope))

    async def research_result(self, task_id: UUID) -> StoredTargetResearch:
        scope = await self._require_scope()
        async with self._sessions() as db:
            result = await db.scalar(
                select(AgentTaskRecord.research_result).where(
                    AgentTaskRecord.id == task_id,
                    AgentTaskRecord.scope_id == scope,
                    AgentTaskRecord.status == "succeeded",
                )
            )
        if result is None:
            raise _not_found()
        return StoredTargetResearch.model_validate(result)

    async def list(
        self,
        scope_id: str | None,
        request_id: UUID | None,
        conversation_id: UUID | None,
        active: bool | None,
        cursor: UUID | None,
    ) -> AgentTaskPage:
        scope = await self._require_scope(scope_id)
        async with self._sessions() as db:
            query = select(AgentTaskRecord).where(AgentTaskRecord.scope_id == scope)
            if request_id is not None:
                row = await db.scalar(query.where(AgentTaskRecord.client_request_id == request_id))
                return AgentTaskPage(tasks=[_snapshot(row)] if row is not None else [])
            if conversation_id is not None:
                query = query.where(AgentTaskRecord.conversation_id == conversation_id)
            if active is not None:
                status = AgentTaskRecord.status.in_(ACTIVE_TASK_STATUSES)
                query = query.where(status if active else ~status)
            if cursor is not None:
                previous = await self._get_authorized(db, cursor, scope)
                query = query.where(
                    (AgentTaskRecord.created_at < previous.created_at)
                    | (
                        (AgentTaskRecord.created_at == previous.created_at)
                        & (AgentTaskRecord.id < cursor)
                    )
                )
            rows = list(
                await db.scalars(
                    query.order_by(
                        AgentTaskRecord.created_at.desc(), AgentTaskRecord.id.desc()
                    ).limit(EVENT_PAGE_SIZE + 1)
                )
            )
        return AgentTaskPage(
            tasks=[_snapshot(row) for row in rows[:EVENT_PAGE_SIZE]],
            next_cursor=rows[EVENT_PAGE_SIZE - 1].id if len(rows) > EVENT_PAGE_SIZE else None,
        )

    async def cancel(self, task_id: UUID) -> AgentTaskSnapshot:
        scope = await self._require_scope()
        async with self._write() as db:
            row = await self._get_authorized(db, task_id, scope)
            if row.status in ACTIVE_TASK_STATUSES and not row.cancel_requested:
                row.cancel_requested = True
                if row.status == "queued":
                    row.status = "cancelled"
                    slot = await db.get(AgentExecutionSlot, self._project_key)
                    if slot is not None and slot.task_id == task_id:
                        await db.delete(slot)
                _append_state(db, row)
            snapshot = _snapshot(row)
        if snapshot.cancel_requested and (live := self._live.get(task_id)) is not None:
            live.cancel.set()
        return snapshot

    @asynccontextmanager
    async def subscription(
        self, task_id: UUID, after_seq: int
    ) -> AsyncIterator[AsyncIterator[AgentTaskEvent]]:
        if self._subscriptions >= SUBSCRIPTION_LIMIT:
            raise AppError("AGENT_TASK_SUBSCRIPTIONS_BUSY", "任务订阅已达上限。", 503)
        self._subscriptions += 1
        try:
            snapshot = await self.get(task_id)
            if after_seq > snapshot.last_seq:
                raise AppError("AGENT_TASK_CURSOR_INVALID", "任务事件序号超出范围。", 400)
            yield self._events(snapshot, after_seq)
        finally:
            self._subscriptions -= 1

    async def _events(
        self, snapshot: AgentTaskSnapshot, after_seq: int
    ) -> AsyncIterator[AgentTaskEvent]:
        scope, task_id = snapshot.task_scope_id, snapshot.task_id
        version = 0
        while True:
            changed = self._changed
            async with self._sessions() as db:
                row = await db.get(AgentTaskRecord, task_id)
                if row is None:
                    return
                snapshot = _snapshot(row)
                events = list(
                    await db.scalars(
                        select(AgentTaskEventRecord)
                        .where(
                            AgentTaskEventRecord.task_id == task_id,
                            AgentTaskEventRecord.seq > after_seq,
                        )
                        .order_by(AgentTaskEventRecord.seq)
                        .limit(EVENT_PAGE_SIZE)
                    )
                )
                states = [_snapshot(row, event) for event in events]
            live = self._live.get(task_id)
            preview = None
            if live is not None and live.version > version:
                preview = AgentTaskPreviewEvent(
                    version=live.version, messages=list(live.messages.values())
                )
            # 先捕获这批数据，再核对当前范围。慢读时下一批会重新授权。
            if await self.connection_scope() != scope:
                return
            if preview is not None:
                yield preview
                version = preview.version
            for state in states:
                yield AgentTaskStateEvent(task=state, seq=state.last_seq)
                after_seq = state.last_seq
            if after_seq < snapshot.last_seq:
                continue
            if snapshot.status not in ACTIVE_TASK_STATUSES:
                return
            try:
                async with asyncio.timeout(2):
                    await changed.wait()
            except TimeoutError:
                pass
            # 合并密集的预览更新，避免逐 token 启动账号读取进程。
            await asyncio.sleep(0.25)

    @asynccontextmanager
    async def legacy_slot(self) -> AsyncIterator[LegacyAgentProgress | None]:
        scope = await self.connection_scope()
        async with self._write() as db:
            if self._closing or await db.get(AgentExecutionSlot, self._project_key) is not None:
                raise _busy()
            db.add(
                AgentExecutionSlot(
                    project=self._project_key,
                    harness="codex",
                    scope_id=scope,
                    may_have_sent=False,
                )
            )
        self._legacy_running = True
        progress = _LegacyProgress(self, scope) if scope is not None else None
        try:
            yield progress
        finally:
            try:
                with CancelScope(shield=True):
                    async with self._write() as db:
                        slot = await db.get(AgentExecutionSlot, self._project_key)
                        if (
                            slot is not None
                            and slot.task_id is None
                            and (
                                not slot.may_have_sent
                                or (progress is not None and progress.settled)
                            )
                        ):
                            await db.delete(slot)
            finally:
                self._legacy_running = False

    async def _record_legacy_send(self, session_id: str) -> str:
        submission_id = uuid7()
        async with self._write() as db:
            slot = await db.get(AgentExecutionSlot, self._project_key)
            slot.conversation_id = UUID(session_id)
            slot.legacy_submission_id = submission_id
            slot.may_have_sent = True
        return str(submission_id)


class _LegacyProgress:
    def __init__(self, tasks: AgentTaskService, scope_id: str) -> None:
        self._tasks = tasks
        self.scope_id = scope_id
        self.settled = False

    async def before_send(self, session_id: str) -> str:
        return await self._tasks._record_legacy_send(session_id)

    async def started(self, turn_id: str) -> None:
        await self._tasks._save_turn(turn_id)

    def finished(self) -> None:
        self.settled = True


def get_agent_task_service(request: Request) -> AgentTaskService:
    return request.app.state.agent_task_service


AgentTaskServiceDep = Annotated[AgentTaskService, Depends(get_agent_task_service)]
