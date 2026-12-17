import asyncio
import sqlite3
import subprocess
import sys
from contextlib import asynccontextmanager, closing
from pathlib import Path

import aiosqlite
import pytest
from fastapi import FastAPI, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.config import BACKEND_ROOT, Settings
from app.infrastructure.database import create_database_engine
from app.infrastructure.http.sessions import get_session, session_factory_scope
from maintenance.backup import backup_database
from migrations.operations import migration_heads


def request_for_engine(engine: AsyncEngine) -> Request:
    app = FastAPI()
    app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return Request({"type": "http", "app": app})


@pytest.mark.anyio
async def test_session_factory_scope_requires_lifespan_and_preserves_existing_scope(
    settings: Settings,
) -> None:
    engine = create_database_engine(settings)
    app = FastAPI()
    request = Request({"type": "http", "app": app})
    session_context = asynccontextmanager(get_session)
    try:
        with pytest.raises(RuntimeError, match="not initialized"):
            async with session_context(request):
                pass
        with session_factory_scope(app, engine):
            original = app.state.session_factory
            with pytest.raises(RuntimeError, match="already initialized"):
                with session_factory_scope(app, engine):
                    pass
            assert app.state.session_factory is original
            async with session_context(request) as session:
                assert (await session.execute(text("SELECT 1"))).scalar() == 1
        assert not hasattr(app.state, "session_factory")
        with pytest.raises(RuntimeError, match="not initialized"):
            async with session_context(request):
                pass
    finally:
        await engine.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize("failure", [RuntimeError, asyncio.CancelledError])
async def test_session_factory_is_cleared_on_exception_or_cancellation(
    settings: Settings, failure: type[BaseException]
) -> None:
    engine = create_database_engine(settings)
    app = FastAPI()
    try:
        with pytest.raises(failure):
            with session_factory_scope(app, engine):
                raise failure()
        assert not hasattr(app.state, "session_factory")
        with session_factory_scope(app, engine):
            assert app.state.session_factory is not None
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_cancelled_request_rolls_back_and_returns_connection(settings: Settings) -> None:
    engine = create_database_engine(settings)
    request = request_for_engine(engine)
    entered = asyncio.Event()
    waiting = asyncio.Event()
    session_context = asynccontextmanager(get_session)
    try:
        async with engine.begin() as connection:
            await connection.exec_driver_sql("CREATE TABLE probe (value TEXT)")

        async def write_then_wait() -> None:
            async with session_context(request) as session:
                async with session.begin():
                    await session.execute(text("INSERT INTO probe VALUES ('not committed')"))
                    entered.set()
                    await waiting.wait()

        task = asyncio.create_task(write_then_wait())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert engine.pool.checkedout() == 0
        async with engine.connect() as connection:
            assert (await connection.exec_driver_sql("SELECT count(*) FROM probe")).scalar() == 0
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_concurrent_requests_receive_independent_sessions(settings: Settings) -> None:
    engine = create_database_engine(settings)
    request = request_for_engine(engine)
    session_context = asynccontextmanager(get_session)
    both_entered = asyncio.Event()
    entered = []

    async def use_session():
        async with session_context(request) as session:
            await session.execute(text("SELECT 1"))
            entered.append(session)
            if len(entered) == 2:
                both_entered.set()
            await both_entered.wait()
            return session

    try:
        first, second = await asyncio.gather(use_session(), use_session())
        assert first is not second
        assert engine.pool.checkedout() == 0
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_cancelled_backup_propagates_and_removes_partial_file(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def cancelled_copy(_source, _target) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(aiosqlite.Connection, "backup", cancelled_copy)
    with pytest.raises(asyncio.CancelledError):
        await backup_database(settings)
    assert list(settings.backup_directory.iterdir()) == []
    assert settings.database_path.is_file()


def test_backup_cli_runs_and_closes_its_async_connections(
    settings: Settings, tmp_path: Path
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "entrypoints.cli",
            "--config",
            str(settings._source_file),
            "db-backup",
        ],
        cwd=BACKEND_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    snapshot = Path(result.stdout.strip())
    assert snapshot.parent == settings.backup_directory
    with closing(sqlite3.connect(snapshot)) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        revisions = {
            row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
        }
        assert revisions == migration_heads()


@pytest.mark.anyio
async def test_backup_cancellation_waits_for_copy_before_closing_target(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()
    finish = asyncio.Event()
    completed = asyncio.Event()
    calls = []

    async def delayed_copy(_source, target) -> None:
        calls.append("copy")
        started.set()
        await finish.wait()
        async with target.execute("CREATE TABLE copied_data (value TEXT)"):
            pass
        completed.set()

    monkeypatch.setattr(aiosqlite.Connection, "backup", delayed_copy)
    task = asyncio.create_task(backup_database(settings))
    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == ["copy"]
    assert completed.is_set()
    assert list(settings.backup_directory.iterdir()) == []
