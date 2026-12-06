"""与账户持仓独立的研究观察列表。"""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import ModelMixin


class ResearchTarget(ModelMixin):
    __tablename__ = "research_targets"
    symbol: Mapped[str] = mapped_column(String(6), unique=True)
    name: Mapped[str] = mapped_column(String(50))
    revision: Mapped[int] = mapped_column(Integer)
