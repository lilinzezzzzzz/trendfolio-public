"""在应用生命周期内发布会话工厂，按 HTTP 请求创建和关闭会话。"""

from collections.abc import AsyncGenerator, Generator
from contextlib import contextmanager

from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.utils.database import new_async_session_maker


@contextmanager
def session_factory_scope(application: FastAPI, engine: AsyncEngine) -> Generator[None]:
    """为应用发布请求工厂，退出时清除；各应用保留独立的资源作用域。"""
    if getattr(application.state, "session_factory", None) is not None:
        raise RuntimeError("Session factory is already initialized")
    try:
        application.state.session_factory = new_async_session_maker(engine)
        yield
    finally:
        del application.state.session_factory


async def get_session(request: Request) -> AsyncGenerator[AsyncSession]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise RuntimeError("Session factory is not initialized; enter lifespan first")
    async with factory() as session:
        yield session
