"""研究策略身份与不可变 Markdown 修订。"""

from uuid import UUID

from sqlalchemy import JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import AppendOnlyModel, ModelMixin


class ResearchStrategy(ModelMixin):
    __tablename__ = "research_strategies"

    key: Mapped[str] = mapped_column(unique=True)
    revision: Mapped[int]
    generation: Mapped[int]
    archived: Mapped[bool]


class StrategyRevision(AppendOnlyModel):
    __tablename__ = "strategy_revisions"
    __table_args__ = (UniqueConstraint("strategy_id", "revision"),)

    strategy_id: Mapped[UUID]
    revision: Mapped[int]
    name: Mapped[str]
    description: Mapped[str]
    symbols: Mapped[list[str]] = mapped_column(JSON)
    markdown: Mapped[str]
