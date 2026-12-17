"""追加式研究记录。"""

from typing import Any

from sqlalchemy.orm import Mapped, mapped_column

from app.utils.database import JSONType

from .base import AppendOnlyModel


class ResearchReport(AppendOnlyModel):
    __tablename__ = "research_reports"
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType())
