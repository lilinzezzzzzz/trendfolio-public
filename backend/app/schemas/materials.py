"""资料检查与按需准备的输入输出，不触发模型调用或生成交易计划。"""

from typing import Any, Literal

from pydantic import Field

from .common import StrictModel


class SeriesSummary(StrictModel):
    rows: int
    first_date: str | None
    last_date: str | None
    source: str | None
    fetched_at: str | None


class MaterialStatus(StrictModel):
    symbol: str
    name: str
    revision: int
    can_reuse: bool
    needs_fetch: bool
    analysis_ready: bool
    calendar_ready: bool
    state: Literal["reusable", "needs_fetch", "needs_calendar", "limited"]
    reasons: list[str]
    raw: SeriesSummary
    qfq: SeriesSummary


class CachedMaterialInventory(StrictModel):
    evidence_revision: str
    assessment_revision: str
    checked_at: str
    expected_session: str | None
    calendar_source: str | None
    calendar_warning: str | None
    status: Literal["ready", "needs_data"]
    materials: list[MaterialStatus]


class MaterialInventory(CachedMaterialInventory):
    scope_revision: str
    collection_revisions: dict[str, str]


class PrepareMaterialInput(StrictModel):
    symbol: str = Field(pattern=r"^\d{6}$")


class CollectionDiagnostic(StrictModel):
    symbol: str
    attempts: list[dict[str, Any]]
    status: Literal["success", "failed"]
    cached_data_as_of: str | None
    data_as_of: str | None = None
    source: str | None = None
    reused: bool | None = None
    intraday_error: str | None = None
    hithink_errors: dict[str, str] | None = None


class CollectionResult(StrictModel):
    calendar_source: str
    coverage_end: str
    daily: list[dict[str, Any]]
    snapshots: dict[str, dict[str, Any]]
    errors: list[str]
    diagnostics: list[CollectionDiagnostic]
    config_fingerprint: str


class MaterialPreparation(StrictModel):
    collection: CollectionResult
    inventory: MaterialInventory
