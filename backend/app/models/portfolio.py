from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.utils.database import JSONType

from .base import AppendOnlyModel, ModelMixin


class Baseline(AppendOnlyModel):
    __tablename__ = "baseline"
    key: Mapped[str] = mapped_column(String(20), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType())


class LedgerEntry(AppendOnlyModel):
    __tablename__ = "ledger_entries"
    __table_args__ = (CheckConstraint("sequence > 0", name="ck_ledger_sequence_positive"),)
    sequence: Mapped[int] = mapped_column(Integer, unique=True)
    request_id: Mapped[str] = mapped_column(String(64), unique=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    symbol: Mapped[str | None] = mapped_column(String(6), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    unit_price: Mapped[str] = mapped_column(String(40), default="0")
    fees_fen: Mapped[int] = mapped_column(Integer, default=0)
    amount_fen: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(String(500), default="")


class HoldingsSnapshot(AppendOnlyModel):
    __tablename__ = "holdings_snapshots"
    request_id: Mapped[str] = mapped_column(String(64), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType())
    # 逻辑关联 ledger_entries.sequence；UUID 不承担账本排序和确认水位。
    covered_ledger_sequence: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=False))


class Preference(ModelMixin):
    __tablename__ = "preferences"
    key: Mapped[str] = mapped_column(String(20), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType())
