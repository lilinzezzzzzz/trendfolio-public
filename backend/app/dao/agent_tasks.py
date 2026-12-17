"""在调用方会话中读写项目执行槽、会话归属、任务和状态事件。"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid7

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import database_time
from app.models.agent_task import (
    AgentExecutionSlot,
    AgentSessionBinding,
    AgentTaskEventRecord,
    AgentTaskRecord,
)
from app.schemas.agent_task import ACTIVE_TASK_STATUSES


class AgentTaskDao:
    def __init__(self, session: AsyncSession, project: str) -> None:
        self.session = session
        self.project = project

    async def slot(self) -> AgentExecutionSlot | None:
        return await self.session.get(AgentExecutionSlot, self.project)

    async def require_slot(self) -> AgentExecutionSlot:
        slot = await self.slot()
        if slot is None:
            raise RuntimeError("项目执行槽不存在")
        return slot

    def reserve(self, scope: str | None, task: AgentTaskRecord | None = None) -> None:
        self.session.add(
            AgentExecutionSlot(
                project=self.project,
                harness="codex",
                scope_id=scope,
                task_id=task.id if task else None,
                conversation_id=task.conversation_id if task else None,
                may_have_sent=False,
            )
        )

    async def release(self, slot: AgentExecutionSlot) -> None:
        await self.session.delete(slot)

    async def binding(self, conversation_id: UUID) -> AgentSessionBinding | None:
        return await self.session.get(AgentSessionBinding, (self.project, "codex", conversation_id))

    def bind(self, conversation_id: UUID, scope: str) -> None:
        self.session.add(
            AgentSessionBinding(
                project=self.project,
                harness="codex",
                conversation_id=conversation_id,
                scope_id=scope,
            )
        )

    async def task(self, task_id: UUID) -> AgentTaskRecord | None:
        return await self.session.get(AgentTaskRecord, task_id)

    async def require_task(self, task_id: UUID) -> AgentTaskRecord:
        row = await self.task(task_id)
        if row is None:
            raise RuntimeError("正在执行的任务不存在")
        return row

    async def by_request(self, scope: str, request_id: UUID) -> AgentTaskRecord | None:
        return await self.session.scalar(
            select(AgentTaskRecord).where(
                AgentTaskRecord.scope_id == scope,
                AgentTaskRecord.client_request_id == request_id,
            )
        )

    def enqueue(
        self,
        scope: str,
        request_id: UUID,
        digest: str,
        conversation_id: UUID | None,
        created_at: datetime,
    ) -> AgentTaskRecord:
        row = AgentTaskRecord(
            id=uuid7(),
            project=self.project,
            harness="codex",
            scope_id=scope,
            client_request_id=request_id,
            request_digest=digest,
            conversation_id=conversation_id,
            status="queued",
            cancel_requested=False,
            created_at=database_time(created_at),
            last_seq=0,
        )
        self.session.add(row)
        return row

    def append_event(self, row: AgentTaskRecord) -> None:
        self.session.add(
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

    async def expired(self, cutoff: datetime) -> list[UUID]:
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
            .order_by(AgentTaskRecord.updated_at, AgentTaskRecord.id)
            .limit(200)
        )
        return list(await self.session.scalars(ids))

    async def prune(self, expired: list[UUID]) -> None:
        await self.session.execute(
            delete(AgentTaskEventRecord).where(AgentTaskEventRecord.task_id.in_(expired))
        )
        await self.session.execute(delete(AgentTaskRecord).where(AgentTaskRecord.id.in_(expired)))

    async def result(self, task_id: UUID, scope: str) -> dict[str, Any] | None:
        return await self.session.scalar(
            select(AgentTaskRecord.research_result).where(
                AgentTaskRecord.id == task_id,
                AgentTaskRecord.scope_id == scope,
                AgentTaskRecord.status == "succeeded",
            )
        )

    async def page(
        self,
        scope: str,
        conversation_id: UUID | None,
        active: bool | None,
        previous: AgentTaskRecord | None,
        limit: int,
    ) -> list[AgentTaskRecord]:
        query = select(AgentTaskRecord).where(AgentTaskRecord.scope_id == scope)
        if conversation_id is not None:
            query = query.where(AgentTaskRecord.conversation_id == conversation_id)
        if active is not None:
            status = AgentTaskRecord.status.in_(ACTIVE_TASK_STATUSES)
            query = query.where(status if active else ~status)
        if previous is not None:
            query = query.where(
                (AgentTaskRecord.created_at < previous.created_at)
                | (
                    (AgentTaskRecord.created_at == previous.created_at)
                    & (AgentTaskRecord.id < previous.id)
                )
            )
        return list(
            await self.session.scalars(
                query.order_by(AgentTaskRecord.created_at.desc(), AgentTaskRecord.id.desc()).limit(
                    limit
                )
            )
        )

    async def events(self, task_id: UUID, after_seq: int, limit: int) -> list[AgentTaskEventRecord]:
        return list(
            await self.session.scalars(
                select(AgentTaskEventRecord)
                .where(
                    AgentTaskEventRecord.task_id == task_id,
                    AgentTaskEventRecord.seq > after_seq,
                )
                .order_by(AgentTaskEventRecord.seq)
                .limit(limit)
            )
        )
