"""上下文源修订元数据；不读取或计算完整行情。"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ResearchReport


class ContextDao:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def source_revision(self) -> dict[str, Any]:
        count, research = (
            await self.session.execute(
                select(func.count(), func.max(ResearchReport.id)).where(
                    ResearchReport.payload["kind"]
                    .as_string()
                    .in_(["session_analysis", "agent_note"])
                )
            )
        ).one()
        return {"research": {"count": count, "latest_id": str(research) if research else None}}
