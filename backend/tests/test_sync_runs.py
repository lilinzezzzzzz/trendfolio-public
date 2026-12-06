"""采集记录按标的筛选；所有记录均为隔离数据库中的合成数据。"""

import pytest

from app.dao.market import MarketDao
from app.utils.database import write_transaction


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
