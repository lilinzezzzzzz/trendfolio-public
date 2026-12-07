from copy import deepcopy
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clock import database_time, timestamp
from app.models import ResearchReport
from app.utils.database import BaseDao


@dataclass(frozen=True)
class ResearchRecord:
    id: str
    created_at: str
    payload: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "created_at": self.created_at, **self.payload}


class ResearchDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._reports = BaseDao(model_cls=ResearchReport)

    @staticmethod
    def _record(row: ResearchReport) -> ResearchRecord:
        return ResearchRecord(str(row.id), timestamp(row.created_at), deepcopy(row.payload))

    async def rows(self, kind: str | None, limit: int = 100) -> list[ResearchRecord]:
        kind_field = ResearchReport.payload["kind"].as_string()
        rows = await self.session.scalars(
            self._reports.select_stmt()
            .where(kind_field.is_(None) if kind is None else kind_field == kind)
            .order_by(ResearchReport.created_at.desc(), ResearchReport.id.desc())
            .limit(limit)
        )
        return [self._record(row) for row in rows]

    async def note_index_rows(self, limit: int) -> list[dict[str, Any]]:
        payload = ResearchReport.payload
        rows = await self.session.execute(
            select(
                ResearchReport.id,
                ResearchReport.created_at,
                payload["category"].as_string().label("category"),
                payload["author"].as_string().label("author"),
                payload["resolves_note_id"].as_string().label("resolves_note_id"),
                payload["based_on_report_id"].as_string().label("based_on_report_id"),
                payload["context_version"].as_string().label("context_version"),
            )
            .where(payload["kind"].as_string() == "agent_note")
            .order_by(ResearchReport.created_at.desc(), ResearchReport.id.desc())
            .limit(limit)
        )
        return [
            {**row, "id": str(row["id"]), "created_at": timestamp(row["created_at"])}
            for row in rows.mappings()
        ]

    async def by_ids(self, ids: list[UUID]) -> list[ResearchRecord]:
        rows = await self._reports.query_by_ids(ids, session=self.session)
        return [self._record(row) for row in rows]

    async def get(self, report_id: UUID | str) -> ResearchRecord | None:
        identity = UUID(report_id) if isinstance(report_id, str) else report_id
        row = await self.session.scalar(
            self._reports.select_stmt().where(ResearchReport.id == identity)
        )
        return self._record(row) if row else None

    async def by_request(self, request_id: str) -> ResearchRecord | None:
        row = await self.session.scalar(
            self._reports.select_stmt().where(
                ResearchReport.payload["request_id"].as_string() == request_id
            )
        )
        return self._record(row) if row else None

    async def latest_ready(self) -> ResearchRecord | None:
        row = await self.session.scalar(
            self._reports.select_stmt()
            .where(
                ResearchReport.payload["kind"].as_string() == "session_analysis",
                ResearchReport.payload["status"].as_string() == "ready",
            )
            .order_by(ResearchReport.created_at.desc(), ResearchReport.id.desc())
            .limit(1)
        )
        return self._record(row) if row else None

    async def insert(self, payload: dict[str, Any], created_at: str) -> ResearchRecord:
        row = self._reports.create(created_at=database_time(created_at), payload=payload)
        await self._reports.insert(row, session=self.session)
        return self._record(row)
