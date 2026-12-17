"""仅测试当前请求连接的可用性，不读取业务表。"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def check_database(session: AsyncSession) -> None:
    await session.execute(text("SELECT 1"))
