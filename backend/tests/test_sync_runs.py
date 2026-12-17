"""采集记录按标的筛选；所有记录均为隔离数据库中的合成数据。"""

from datetime import timedelta

import pytest
from sqlalchemy import event

from app.dao.market import MarketDao
from app.utils.database import write_transaction
from tests.research_helpers import MONDAY


async def test_sync_runs_filter_before_recent_limit(study, client):
    dao = MarketDao(study)
    async with write_transaction(dao.session):
        for symbol in ("123456", "654321"):
            for index in range(35):
                await dao.insert_sync_run(
                    symbol,
                    "success",
                    f"synthetic-{symbol}-{index}",
                    "2026-01-01T16:00:00+08:00",
                )

    all_rows = client.get("/api/v1/sync-runs").json()
    assert len(all_rows) == 30
    assert {row["symbol"] for row in all_rows} == {"654321"}

    response = client.get("/api/v1/sync-runs", params={"symbol": "123456"})
    assert response.status_code == 200
    selected = response.json()
    assert {row["symbol"] for row in selected} == {"123456"}
    assert [row["detail"] for row in selected] == [
        f"synthetic-123456-{index}" for index in reversed(range(5, 35))
    ]
    assert client.get("/api/v1/sync-runs", params={"symbol": "000000"}).json() == []


@pytest.mark.parametrize("symbol", ["", "abc", "12345", "1234567"])
def test_sync_runs_rejects_invalid_symbol(client, symbol):
    assert client.get("/api/v1/sync-runs", params={"symbol": symbol}).status_code == 422


async def test_daily_series_batches_keep_order_gaps_and_last_visible_attempt(study):
    dao = MarketDao(study)
    symbols = ["515880", *[f"2{index:05}" for index in range(8)]]
    async with write_transaction(study):
        for symbol in (symbols[0], symbols[-1]):
            await dao.insert_sync_run(symbol, "success", "first", MONDAY.isoformat())
            await dao.insert_sync_run(symbol, "failed", "tie", MONDAY.isoformat())
            await dao.insert_sync_run(
                symbol,
                "success",
                "earlier",
                (MONDAY - timedelta(seconds=1)).isoformat(),
            )
            await dao.insert_sync_run(
                symbol,
                "success",
                "future",
                (MONDAY + timedelta(seconds=1)).isoformat(),
            )
    queries = []

    def observe(connection, cursor, statement, parameters, context, many):
        if statement.lstrip().startswith("SELECT"):
            queries.append(statement)

    engine = study.bind.sync_engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        records = {symbol: series async for symbol, series in dao.daily_series(symbols, MONDAY)}
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert list(records) == symbols
    assert len(queries) == 3  # 两批日线，共用一次最近采集状态查询。
    assert len(records["515880"].qfq) == len(records["515880"].raw) == 100
    assert records[symbols[1]].latest is None
    assert not records[symbols[-1]].raw
    for symbol in (symbols[0], symbols[-1]):
        attempt = records[symbol].latest
        assert attempt is not None
        assert attempt.detail == "tie"
        assert attempt.status == "failed"
        assert attempt.created_at == MONDAY
