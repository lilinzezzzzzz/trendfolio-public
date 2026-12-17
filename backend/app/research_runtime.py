"""脚本研究的异步会话生命周期，与HTTP应用使用同一配置和数据库。"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.database import new_async_session_maker

from .config import Settings
from .infrastructure.database import check_database_revision, create_database_engine


@asynccontextmanager
async def research_session(settings: Settings) -> AsyncGenerator[AsyncSession]:
    engine = create_database_engine(settings)
    try:
        await check_database_revision(engine, settings)
        factory = new_async_session_maker(engine)
        async with factory() as session:
            yield session
    finally:
        await engine.dispose()
