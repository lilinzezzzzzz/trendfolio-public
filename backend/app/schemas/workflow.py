from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from .common import StrictModel


class AnalysisInput(StrictModel):
    slot: Literal["premarket", "midday", "close"]
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")


class ContextSelection(StrictModel):
    strategy_id: str = Field(default="default", min_length=1, max_length=64)
    symbols: list[Annotated[str, Field(pattern=r"^[0-9]{6}$")]] | None = Field(
        default=None, min_length=1, max_length=1000
    )


class NoteInput(StrictModel):
    request_id: str = Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")
    category: Literal["analysis", "plan", "review"] = "analysis"
    author: Literal["user", "agent"] = "user"
    body: str = Field(min_length=1, max_length=6000)
    resolves_note_id: UUID | None = None
    based_on_report_id: UUID | None = None
    context_version: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def content(self) -> Self:
        if not self.body.strip():
            raise ValueError("研究笔记不能只有空白")
        return self


class IntradayInput(StrictModel):
    symbol: str = Field(pattern=r"^\d{6}$")
    price: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    as_of: datetime
    fetched_at: datetime
    adjustment: Literal["raw"]
    final_daily_bar: Literal[False]
    source: str = Field(min_length=3, max_length=250)
    timestamp_kind: Literal["minute_bar_end", "provider_quote_time"]
    collection_notes: list[str] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def timestamps(self) -> Self:
        if (
            self.as_of.tzinfo is None
            or self.fetched_at.tzinfo is None
            or self.as_of > self.fetched_at
        ):
            raise ValueError("快照和采集时间必须带时区，且报价不能晚于采集时间")
        return self


class PortableContext(BaseModel):
    export_format: str
    context: dict[str, Any]
    market_evidence: dict[str, Any]


class PreparedContext(BaseModel):
    context: dict[str, Any]


class AnalysisReceipt(BaseModel):
    created: bool
    report: dict[str, Any]
    context_warning: str | None


class NoteReceipt(BaseModel):
    created: bool
    note: dict[str, Any]
    context_warning: str | None
