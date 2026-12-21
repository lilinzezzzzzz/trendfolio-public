"""Frozen input and validated output of a single-ETF Codex forecast."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.schemas.agent_task import TaskScopeId
from app.schemas.common import StrictModel
from app.schemas.research import IndicatorContract, KeyLevel, ResearchBar

VersionId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
EvidenceRef = Annotated[
    str, Field(pattern=r"^(indicators|calendar|qfq:[0-9]{4}-[0-9]{2}-[0-9]{2})$")
]
ForecastText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)
]


class TargetResearchSubmission(StrictModel):
    task_scope_id: TaskScopeId
    client_request_id: UUID
    context_version: VersionId


class ForecastGap(StrictModel):
    reason: str
    blocking: bool


class HithinkSummary(StrictModel):
    nav_date: date | None
    unit_nav: str | None
    adj_nav: str | None
    nav_fetched_at: str | None
    daily_fetched_at: str | None
    window: list[date] | None
    compared_prices: int
    prices_match: bool | None


class TargetResearchEvidence(StrictModel):
    hithink: HithinkSummary | None = None
    symbol: str
    context_version: VersionId
    evidence_version: VersionId
    prepared_at: str
    evidence_cutoff: str | None
    framework_version: str
    framework_revision: VersionId
    strategy_revision: int
    calculation_revision: VersionId
    calendar_source: str | None
    calendar_coverage_start: date | None
    calendar_coverage_end: date | None
    forecast_sessions: list[date]
    qfq: list[ResearchBar]
    indicator_contract: IndicatorContract
    metrics: dict[str, float | str | None]
    key_levels: list[KeyLevel]
    gaps: list[ForecastGap]


class ForecastClaim(StrictModel):
    ref: EvidenceRef
    observation: ForecastText


class ForecastScenario(StrictModel):
    direction: Literal["up", "down", "flat"]
    condition: ForecastText
    outlook: ForecastText
    invalidation: ForecastText
    supporting_evidence: list[ForecastClaim] = Field(min_length=1, max_length=2)
    opposing_evidence: list[ForecastClaim] = Field(min_length=1, max_length=2)


class ForecastScenarios(StrictModel):
    baseline: ForecastScenario
    improvement: ForecastScenario
    deterioration: ForecastScenario


class TargetResearchForecast(StrictModel):
    schema_version: Literal["etf-forecast-1"]
    symbol: str = Field(pattern=r"^[0-9]{6}$")
    start_session: date
    end_session: date
    verification: ForecastText
    scenarios: ForecastScenarios


class StoredTargetResearch(StrictModel):
    context_version: VersionId
    evidence_version: VersionId
    forecast: TargetResearchForecast


class TargetResearchResult(StrictModel):
    evidence: TargetResearchEvidence
    forecast: TargetResearchForecast
    archived_note_id: UUID | None = None
    note_export_pending: bool = False


class TargetResearchArchiveReceipt(StrictModel):
    note_id: UUID
    created: bool
    context_version: VersionId
    evidence_version: VersionId
