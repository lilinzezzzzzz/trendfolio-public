import asyncio
import sys
from datetime import datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.composition import create_services
from app.config import SHANGHAI, get_settings
from app.errors import DomainError
from app.infrastructure import processes
from app.infrastructure.database import create_database_engine
from app.models import LedgerEntry
from app.schemas.portfolio import EntryInput
from app.services.market import MarketService


async def test_concurrent_ledger_writes_cannot_overspend(study, settings):
    engine = create_database_engine(settings.model_copy(update={"sqlite_timeout_seconds": 2.0}))
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def buy(request_id):
        async with factory() as session:
            try:
                await create_services(session, get_settings()).portfolio.add_entry(
                    EntryInput(
                        request_id=request_id,
                        kind="buy",
                        symbol="515880",
                        quantity=800,
                        unit_price="1",
                        occurred_at=datetime(2026, 10, 23, 16, tzinfo=SHANGHAI),
                    ),
                )
                return "created"
            except DomainError:
                return "rejected"

    try:
        assert sorted(await asyncio.gather(buy("synthetic-buy-one"), buy("synthetic-buy-two"))) == [
            "created",
            "rejected",
        ]
        async with factory() as session:
            state = await create_services(session, get_settings()).portfolio.overview()
            assert state["cash_fen"] == 20000
            assert state["positions"][0]["quantity"] == 1800
            assert (await session.scalar(select(func.count()).select_from(LedgerEntry))) == 1
    finally:
        await engine.dispose()


async def test_cancelled_provider_is_reaped_and_not_restarted(monkeypatch):
    original = asyncio.create_subprocess_exec
    owned = []
    started = asyncio.Event()

    async def spawn(*args, **kwargs):
        process = await original(*args, **kwargs)
        owned.append(process)
        started.set()
        return process

    monkeypatch.setattr(processes.asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(
        processes.run_provider([sys.executable, "-c", "import time; time.sleep(30)"], 30)
    )
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(owned) == 1
    assert owned[0].returncode is not None


async def test_cancelled_collection_does_not_retry(study, monkeypatch):
    from unittest.mock import AsyncMock

    fetch = AsyncMock(side_effect=asyncio.CancelledError())
    monkeypatch.setattr(MarketService, "sync_symbol", fetch)
    with pytest.raises(asyncio.CancelledError):
        await create_services(study, get_settings()).workflow_data.sync()
    fetch.assert_awaited_once()


async def test_write_service_preserves_caller_owned_transaction(study):
    await study.rollback()
    async with study.begin():
        await study.execute(text("CREATE TABLE caller_probe (value TEXT)"))
        await study.execute(text("INSERT INTO caller_probe VALUES ('owned')"))
        with pytest.raises(RuntimeError, match="idle session"):
            await create_services(study, get_settings()).portfolio.add_entry(
                EntryInput(
                    request_id="synthetic-owned-transaction",
                    kind="deposit",
                    amount_fen=100,
                    occurred_at=datetime(2026, 10, 23, 16, tzinfo=SHANGHAI),
                ),
            )
        assert study.in_transaction()
    assert (await study.execute(text("SELECT value FROM caller_probe"))).scalar() == "owned"
