import sqlite3
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from alembic.migration import MigrationContext
from fastapi import Depends, FastAPI, Request
from sqlalchemy import URL, Connection, event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
)

from app.config import PROJECT_ROOT, Settings, validate_filename
from app.utils.database import new_async_engine, new_async_session_maker
from app.utils.path_safety import validate_runtime_paths
from migrations.operations import migration_heads

MIN_SQLITE_VERSION = (3, 51, 3)


def check_sqlite_version() -> None:
    if sqlite3.sqlite_version_info < MIN_SQLITE_VERSION:
        raise RuntimeError(
            "SQLite 3.51.3+ is the data-integrity baseline for the WAL-reset fix; "
            f"this Python uses {sqlite3.sqlite_version}."
        )


def _resolve_database_path(settings: Settings, database_path: Path | None) -> Path:
    target = settings.database_path if database_path is None else database_path
    if not target.is_absolute():
        raise ValueError("Database target must be an absolute path")
    target = target.resolve()
    if database_path is not None:
        validate_filename(target.name)
        validate_runtime_paths(
            PROJECT_ROOT,
            frontend_dir=settings.frontend_dir,
            frontend_clean_output=settings.frontend_clean_output,
            data_dir=target.parent,
            backup_directory=settings.backup_directory,
            logging_directory=settings.logging.directory,
            temporary_directory=settings.testing.temporary_directory,
            database_filename=target.name,
            logging_filename=settings.logging.filename,
            extra_private_paths={
                "research.storage.workflow_dir": settings.research.storage.workflow_dir
            },
        )
    return target


def _configure_sqlite_connection(connection: Any, settings: Settings) -> None:
    # aiosqlite 的事件适配器通过 SQLAlchemy 的 greenlet 桥接等待驱动 I/O。
    cursor = connection.cursor()
    try:
        cursor.execute(f"PRAGMA journal_mode={settings.database.journal_mode}")
        mode = cursor.fetchone()[0]
        if mode.upper() != settings.database.journal_mode:
            raise RuntimeError("Could not enable configured SQLite journal mode.")
        cursor.execute(f"PRAGMA synchronous={settings.database.synchronous}")
    finally:
        cursor.close()


def create_database_engine(
    settings: Settings,
    *,
    database_path: Path | None = None,
    allow_create: bool = False,
) -> AsyncEngine:
    target = _resolve_database_path(settings, database_path)
    check_sqlite_version()
    if allow_create:
        target.parent.mkdir(parents=True, exist_ok=True)
    elif not target.is_file():
        raise RuntimeError(
            "Database missing. Run entrypoints.cli db-upgrade with the same --config file."
        )

    engine = new_async_engine(
        database_uri=URL.create("sqlite+aiosqlite", database=str(target)),
        echo=False,
        sqlite_allow_create=allow_create,
        sqlite_busy_timeout_ms=int(settings.sqlite_timeout_seconds * 1000),
        sqlite_explicit_transactions=True,
        pool_size=settings.database.pool_size,
        max_overflow=settings.database.max_overflow,
        pool_timeout=settings.database.pool_timeout_seconds,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def configure_connection(connection, _record: object) -> None:
        _configure_sqlite_connection(connection, settings)

    return engine


async def check_database_revision(engine: AsyncEngine, settings: Settings) -> None:
    def current_heads(connection: Connection) -> set[str]:
        return set(MigrationContext.configure(connection).get_current_heads())

    async with engine.connect() as connection:
        current = await connection.run_sync(current_heads)
    if current != migration_heads():
        raise RuntimeError(
            "Database schema is not current. "
            "Run entrypoints.cli db-upgrade with the same --config file."
        )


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


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise RuntimeError("Session factory is not initialized; enter lifespan first")
    async with factory() as session:
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]
