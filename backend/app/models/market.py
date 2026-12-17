"""日线、采集记录、交易日历与行情批次修订。"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.database import JSONType

from .base import ModelMixin


class MarketVersion(ModelMixin):
    __tablename__ = "market_versions"
    # 逻辑关联 daily_bars.symbol，不删除或级联修改历史行情。
    symbol: Mapped[str] = mapped_column(String(6), unique=True)
    revision: Mapped[int] = mapped_column(Integer)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DailyBar(ModelMixin):
    __tablename__ = "daily_bars"
    __table_args__ = (UniqueConstraint("symbol", "trade_date", "adjustment"),)
    symbol: Mapped[str] = mapped_column(String(6), index=True)
    trade_date: Mapped[str] = mapped_column(String(10), index=True)
    adjustment: Mapped[str] = mapped_column(String(8))
    open: Mapped[str] = mapped_column(String(40))
    high: Mapped[str] = mapped_column(String(40))
    low: Mapped[str] = mapped_column(String(40))
    close: Mapped[str] = mapped_column(String(40))
    volume: Mapped[str] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(160))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=False))


class SyncRun(ModelMixin):
    __tablename__ = "sync_runs"
    symbol: Mapped[str] = mapped_column(String(6))
    status: Mapped[str] = mapped_column(String(20))
    detail: Mapped[str] = mapped_column(Text)


class CalendarRecord(ModelMixin):
    __tablename__ = "trading_calendar"
    key: Mapped[str] = mapped_column(String(20), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType())
