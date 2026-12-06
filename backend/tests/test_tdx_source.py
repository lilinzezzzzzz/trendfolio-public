"""通达信成对采集、分页、收盘过滤与失败清理；全部为合成行情。"""

import asyncio
import json
import struct
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pytdxdata.models import Adjust, KlinePeriod

from app.config import SHANGHAI, load_settings
from app.errors import CollectionError
from app.providers import tdx_worker
from app.providers.market import MarketDataProvider
from app.research_settings import TdxSettings
from tests.helpers import read_config, save_config, write_config


def bar(day, **changes):
    return SimpleNamespace(
        market=1,
        code="588000",
        year=day.year,
        month=day.month,
        day=day.day,
        open=0.99999998,
        high=1.10000002,
        low=0.89999998,
        close=1.00000002,
        vol=10000.0,
        **changes,
    )


def connection_settings():
    return TdxSettings.model_validate(
        {
            "servers": [{"host": "192.0.2.10", "port": 7709}, {"host": "192.0.2.11", "port": 7709}],
            "timeout_seconds": 2,
        }
    )


async def test_tdx_selection_and_connection_parameters_reach_worker(settings):
    runner = AsyncMock(side_effect=TimeoutError("synthetic stop before IO"))
    with pytest.raises(CollectionError, match="tdx.*超时"):
        await MarketDataProvider(settings.research.data, runner).daily(
            "588000", datetime(2026, 10, 26, 14, 0, tzinfo=SHANGHAI)
        )
    command, timeout = runner.await_args.args
    assert command[2] == "app.providers.tdx_worker"
    assert command[3:8] == ["588000", "20231021", "20261025", "--interface", "tdx_mac_daily"]
    assert json.loads(command[-1]) == settings.research.data.sources.tdx.model_dump(
        exclude={"interface"}
    )
    assert timeout == settings.research.data.daily.timeout_seconds


async def test_pagination_reads_entire_window_and_excludes_unfinished_day():
    end = date(2026, 10, 23)
    all_days = [end - timedelta(days=i) for i in range(-1, 731)]
    first = [bar(day) for day in sorted(all_days[:700])]
    second = [bar(day) for day in sorted(all_days[700:])]
    connection = SimpleNamespace(execute=AsyncMock(side_effect=[first, second]))
    rows = await tdx_worker.read_series(connection, "588000", end - timedelta(days=730), end, "raw")
    assert len(rows) == 731
    assert rows[0]["trade_date"] == (end - timedelta(days=730)).isoformat()
    assert rows[-1]["trade_date"] == end.isoformat()
    assert rows[-1]["close"] == "1.000000"
    assert rows[-1]["volume"] == "10000.0"
    assert [call.args[0].start for call in connection.execute.await_args_list] == [0, 700]


async def test_pagination_that_repeats_a_page_is_rejected():
    end = date(2026, 10, 23)
    page = [bar(end - timedelta(days=i)) for i in range(700)]
    connection = SimpleNamespace(execute=AsyncMock(return_value=page))
    with pytest.raises(ValueError, match="未向历史推进"):
        await tdx_worker.read_series(connection, "588000", end - timedelta(days=1000), end, "qfq")


@pytest.mark.parametrize("invalid", ["code", "duplicate", "empty"])
async def test_invalid_upstream_data_is_rejected(invalid):
    day = date(2026, 10, 23)
    row = bar(day)
    if invalid == "code":
        row.code = "515050"
    rows = [] if invalid == "empty" else [row, row] if invalid == "duplicate" else [row]
    connection = SimpleNamespace(execute=AsyncMock(return_value=rows))
    with pytest.raises(ConnectionError if invalid == "empty" else ValueError):
        await tdx_worker.read_series(connection, "588000", day, day, "raw")


async def test_partial_node_failure_restarts_both_adjustments_and_closes_connections(monkeypatch):
    day = date(2026, 10, 23)
    first = SimpleNamespace(
        connect=AsyncMock(),
        close=AsyncMock(),
        execute=AsyncMock(side_effect=[[bar(day)], ConnectionError("synthetic qfq failure")]),
    )
    second = SimpleNamespace(
        connect=AsyncMock(),
        close=AsyncMock(),
        execute=AsyncMock(side_effect=[[bar(day)], [bar(day)]]),
    )
    factory = Mock(side_effect=[first, second])
    monkeypatch.setattr(tdx_worker, "TdxConnection", factory)
    monkeypatch.setattr(tdx_worker, "version", lambda name: "synthetic")
    result = await tdx_worker.collect("588000", day, day, connection_settings())
    assert result["source"] == "tdx:pytdxdata:synthetic:mac_daily:192.0.2.11:7709:volume_shares"
    assert [row["adjustment"] for row in result["bars"]] == ["raw", "qfq"]
    assert [int(call.args[0].adjust) for call in second.execute.await_args_list] == [0, 1]
    first.close.assert_awaited_once()
    second.close.assert_awaited_once()
    assert factory.call_args_list[0].args == ("192.0.2.10", 7709, 2)


async def test_adjustment_date_mismatch_fails_without_returning_partial_sample(monkeypatch):
    day = date(2026, 10, 23)
    connection = SimpleNamespace(
        connect=AsyncMock(),
        close=AsyncMock(),
        execute=AsyncMock(side_effect=[[bar(day)], [bar(day - timedelta(days=1))]]),
    )
    monkeypatch.setattr(tdx_worker, "TdxConnection", lambda *args: connection)
    with pytest.raises(ValueError, match="交易日不一致"):
        await tdx_worker.collect("588000", day - timedelta(days=1), day, connection_settings())
    connection.close.assert_awaited_once()


async def test_cancelled_collection_closes_connection_without_retry(monkeypatch):
    connection = SimpleNamespace(
        connect=AsyncMock(side_effect=asyncio.CancelledError()), close=AsyncMock()
    )
    factory = Mock(return_value=connection)
    monkeypatch.setattr(tdx_worker, "TdxConnection", factory)
    with pytest.raises(asyncio.CancelledError):
        await tdx_worker.collect(
            "588000", date(2026, 1, 1), date(2026, 10, 23), connection_settings()
        )
    connection.close.assert_awaited_once()
    factory.assert_called_once()


@pytest.mark.parametrize(
    "changes",
    [
        {"tdx": {"servers": [], "timeout_seconds": 2}},
        {"tdx": {"servers": [{"host": "not-an-ip", "port": 7709}], "timeout_seconds": 2}},
        {"tdx": {"servers": [{"host": "192.0.2.10", "port": 0}], "timeout_seconds": 2}},
        {"tdx": {"servers": [{"host": "192.0.2.10", "port": 7709}], "timeout_seconds": 0}},
        {"tdx": {"servers": [{"host": "192.0.2.10", "port": 7709}] * 2, "timeout_seconds": 2}},
    ],
)
def test_invalid_tdx_configuration_fails_before_collection(tmp_path, changes):
    path = write_config(tmp_path)
    data = read_config(path)
    data["research"]["data"]["sources"]["tdx"].update(changes["tdx"])
    save_config(path, data)
    with pytest.raises(ValueError):
        load_settings(path)


def test_tdx_node_change_invalidates_batch_fingerprint(settings):
    original = settings.research.data
    changed = original.model_copy(deep=True)
    changed.sources.tdx.servers[0].host = "192.0.2.10"
    assert original.daily_request_fingerprint() != changed.daily_request_fingerprint()


@pytest.mark.parametrize("failure", ["short", "symbol", "market", "truncated"])
def test_mac_response_identity_and_length_are_validated(failure):
    command = tdx_worker.DailyKlineCommand(1, "588000", KlinePeriod.DAY, Adjust.NONE, 0, 700)
    code = b"515050" if failure == "symbol" else b"588000"
    market = 0 if failure == "market" else 1
    body = struct.pack("<H22sHBHI", market, code, 4, 0, 1, 0)
    if failure == "short":
        body = body[:5]
    elif failure != "truncated":
        body += struct.pack("<II7f", 20261023, 0, 1, 1.1, 0.9, 1, 100, 10000, 0)
    with pytest.raises((ValueError, ConnectionError)):
        command.parse_response(body)


async def test_empty_history_page_cannot_be_mistaken_for_a_complete_window():
    end = date(2026, 10, 23)
    page = [bar(end - timedelta(days=i)) for i in range(700)]
    connection = SimpleNamespace(execute=AsyncMock(side_effect=[page, []]))
    with pytest.raises(ConnectionError, match="第2页"):
        await tdx_worker.read_series(connection, "588000", end - timedelta(days=1000), end, "raw")
