"""资料检查与按需准备的输入输出，不触发模型调用或生成交易计划。"""

from typing import Literal

from pydantic import Field

from .portfolio import StrictModel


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


class MaterialInventory(StrictModel):
    evidence_revision: str
    assessment_revision: str
    checked_at: str
    expected_session: str | None
    calendar_source: str | None
    calendar_warning: str | None
    status: Literal["ready", "needs_data"]
    materials: list[MaterialStatus]


class PrepareMaterialInput(StrictModel):
    symbol: str = Field(pattern=r"^\d{6}$")
