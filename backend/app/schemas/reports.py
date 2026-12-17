"""账户快照报告的外层契约。归档正文按写入时的版本读取。"""

from typing import Any
from uuid import UUID

from pydantic import BaseModel


class ReportSummary(BaseModel):
    id: UUID
    created_at: str


class ResearchExport(BaseModel):
    schema_version: str
    generated_at: str
    portfolio: dict[str, Any]
    research_targets: list[dict[str, Any]]
    trends: list[dict[str, Any]]
    ledger: list[dict[str, Any]]
    privacy_notice: str


class SnapshotReceipt(BaseModel):
    id: str
    created_at: str
    payload: ResearchExport
