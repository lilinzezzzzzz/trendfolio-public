"""行情和交易日历的输入与输出。"""

import csv
import io
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.errors import DomainError
from app.schemas.common import StrictModel


class BarInput(StrictModel):
    trade_date: date
    adjustment: Literal["raw", "qfq"]
    open: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    high: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    low: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    close: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    volume: Decimal = Field(ge=0, max_digits=24, decimal_places=4)

    @model_validator(mode="after")
    def check_ohlc(self):
        if self.high < max(self.open, self.close, self.low) or self.low > min(
            self.open, self.close
        ):
            raise ValueError("OHLC价格关系不合法")
        return self


class MarketImport(StrictModel):
    source: str = Field(min_length=3, max_length=160)
    bars: list[BarInput] = Field(min_length=1, max_length=12000)

    @classmethod
    def from_csv(cls, text: str, source: str) -> MarketImport:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
        required = {"trade_date", "adjustment", "open", "high", "low", "close", "volume"}
        if (
            not reader.fieldnames
            or len(reader.fieldnames) != len(required)
            or set(reader.fieldnames) != required
        ):
            raise DomainError("CSV列必须为 trade_date,adjustment,open,high,low,close,volume")
        return cls.model_validate({"source": source, "bars": list(reader)})


class CalendarInput(StrictModel):
    source: str = Field(min_length=3, max_length=250)
    coverage_start: date
    coverage_end: date
    sessions: list[date] = Field(min_length=1, max_length=20000)

    @model_validator(mode="after")
    def check_range(self):
        if self.coverage_end < self.coverage_start:
            raise ValueError("日历覆盖范围无效")
        if len(set(self.sessions)) != len(self.sessions):
            raise ValueError("日历交易日重复")
        if any(d < self.coverage_start or d > self.coverage_end for d in self.sessions):
            raise ValueError("交易日超出声明覆盖范围")
        return self


class BarOutput(BaseModel):
    trade_date: str
    adjustment: Literal["raw", "qfq"]
    open: str
    high: str
    low: str
    close: str
    volume: str
    source: str
    fetched_at: str


class BarHistory(BaseModel):
    symbol: str
    adjustment: Literal["raw", "qfq"]
    bars: list[BarOutput]


class MarketResult(BaseModel):
    symbol: str
    sessions: int
    last_date: str
    source: str
    mode: Literal["replace_entire_series"]


class SyncRunOutput(BaseModel):
    id: UUID
    symbol: str
    status: str
    detail: str
    created_at: str


class CalendarStatus(BaseModel):
    calendar: CalendarInput | None
    expected_session: str | None
    warning: str | None
