"""历史份额的时间边界、换手分布与波段累计。"""

from collections import Counter
from datetime import datetime, timedelta

import httpx
import pytest

from app.config import SHANGHAI, Settings
from app.domain.trading_windows import swing_window
from app.domain.turnover import turnover_report
from app.domain.volume_windows import historical_windows
from app.infrastructure.files import FileStorage
from app.providers.fund_shares import parse_shares, share_history
from app.providers.volume_price import MinuteSources
from app.providers.volume_price_supplemental import SupplementalSources
from app.schemas.turnover import ShareHistory, ShareObservation
from app.services.historical_volume import expand_minutes
from tests.test_intraday_metrics import DAYS, NOW, SESSIONS, SYMBOL, TODAY, frozen, grid

CALENDAR = [*SESSIONS[-21:], TODAY]


def observation(day: str, shares: int = 10000) -> ShareObservation:
    return ShareObservation(
        symbol=SYMBOL,
        stat_date=day,
        source="SSE",
        raw_unit="万份",
        raw_value=str(shares / 10000),
        shares=shares,
        fetched_at=datetime.fromisoformat(f"{day}T19:00").replace(tzinfo=SHANGHAI),
    )


def history() -> ShareHistory:
    return ShareHistory(observations={d: [observation(d)] for d in CALENDAR[:-1]}, gaps={})


def test_exchange_units_and_identity() -> None:
    row = {"STAT_DATE": TODAY, "SEC_CODE": SYMBOL, "TOT_VOL": "12.3456"}
    payload = {"result": [row]}
    item = parse_shares(payload, SYMBOL, [TODAY], NOW)[TODAY]
    assert item is not None and item.shares == 123456
    assert not parse_shares(payload, "510300", [TODAY], NOW)
    assert not parse_shares(payload, SYMBOL, DAYS, NOW)
    assert parse_shares({"result": [row, row]}, SYMBOL, [TODAY], NOW) == {TODAY: None}
    for value in ("0", "-1", "3,2", "NaN", "1.00001", True):
        invalid = {"result": [dict(row, TOT_VOL=value)]}
        assert parse_shares(invalid, SYMBOL, [TODAY], NOW) == {TODAY: None}
    cols = {"current_size": "基金规模<br>(万份)"}
    table = {
        "metadata": {"catalogid": "scsj_fund_jjgm", "cols": cols},
        "data": [
            {"fund_code": "159915", "size_date": TODAY, "current_size": "1,234"},
            {"fund_code": "159915", "size_date": DAYS[-1], "current_size": "-"},
        ],
    }
    batch = parse_shares([table], "159915", [DAYS[-1], TODAY], NOW)
    assert batch[DAYS[-1]] is None
    item = batch[TODAY]
    assert item is not None and item.shares == 12340000
    cols["current_size"] = "基金规模(份)"
    item = parse_shares([table], "159915", [TODAY], NOW)[TODAY]
    assert item is not None and item.shares == 1234
    cols["current_size"] = "基金规模(元)"
    with pytest.raises(ValueError, match="单位"):
        parse_shares([table], "159915", [TODAY], NOW)


def test_per_day_denominators_midrank_and_gaps() -> None:
    times = grid("13:05")
    data = frozen(CALENDAR, times)
    windows = historical_windows(data, TODAY, DAYS, times)
    series = history()
    for day, shares in zip(DAYS[-6:-1], [20000, 20000, 10000, 10000, 5000], strict=True):
        series.observations[day] = [observation(day, shares)]
    result = turnover_report(data, windows, series, CALENDAR, [], {}, None)["as_of"]["windows"]
    assert result["since_open"]["current"]["turnover_pct"] == 125
    assert result["60m"]["status"] == "insufficient_minutes"
    assert result["5m"]["current"]["turnover_pct"] == 5
    five = result["5m"]["periods"]["5d"]
    assert five["median_turnover_pct"] == 5
    assert five["percentile_pct"] == 60
    assert five["relative_turnover"] == 1
    assert result["5m"]["periods"]["20d"]["percentile_pct"] == 52.5
    del series.observations[CALENDAR[0]]
    periods = turnover_report(data, windows, series, CALENDAR, [], {}, None)["as_of"]["windows"]
    assert periods["5m"]["periods"]["5d"] == five
    long = periods["5m"]["periods"]["20d"]
    assert long["valid_count"] == 19 and DAYS[0] in long["gaps"]
    assert long["percentile_pct"] is None and long["median_turnover_pct"] is None


def test_versions_cutoff_and_split() -> None:
    times = grid("10:00")
    data = frozen(CALENDAR, times)
    windows = historical_windows(data, TODAY, DAYS, times)
    series = history()
    previous = DAYS[-1]
    newer = observation(previous, 20000)
    newer.fetched_at = NOW
    series.observations[previous].append(newer)

    def current(mode: str, changes: list[str] | None) -> dict:
        report = turnover_report(data, windows, series, CALENDAR, changes, {}, None)
        return report[mode]["windows"]["since_open"]["current"]

    assert current("as_of", [])["turnover_pct"] == 30
    assert current("retrospective", [])["turnover_pct"] == 15
    series.observations[previous] = [newer]
    assert current("as_of", [])["lag_sessions"] == 2
    newer.disclosed_at = NOW.replace(hour=10, minute=0)
    assert current("as_of", [])["turnover_pct"] == 15
    newer.disclosed_at += timedelta(seconds=1)
    assert current("as_of", [])["lag_sessions"] == 2
    for changes in ([TODAY], None):
        for mode in ("as_of", "retrospective"):
            assert "份额" in current(mode, changes)["reason"]
    for versions in series.observations.values():
        for item in versions:
            item.fetched_at = NOW
    assert "reason" in current("as_of", [])


@pytest.mark.parametrize(
    ("start", "confirmation"),
    [
        (TODAY + "T09:31", None),
        (TODAY + "T09:31", TODAY + "T10:01"),
        (TODAY + "T09:35", TODAY + "T09:34"),
        (DAYS[-1] + "T12:30", TODAY + "T09:35"),
        ("2024-01-01T09:31", TODAY + "T09:35"),
    ],
)
def test_invalid_swing(start: str, confirmation: str | None) -> None:
    with pytest.raises(ValueError):
        swing_window(
            CALENDAR, SYMBOL, NOW.replace(hour=10, minute=0), grid("10:00"), start, confirmation
        )


async def test_swing_extends_history_without_counting_future_minutes(
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    times = grid("10:00")
    confirm = TODAY + "T09:50"
    cutoff = NOW.replace(hour=10, minute=0)
    swing_window_input = swing_window(CALENDAR, SYMBOL, cutoff, times, DAYS[-2] + "T14:53", confirm)
    assert swing_window_input is not None
    ranges = swing_window_input.ranges
    evidence = {
        "target": frozen([DAYS[-1], TODAY], times),
        "binding": {"symbol": SYMBOL, "trade_date": TODAY},
        "continuous_minutes": times,
    }
    evidence["target"]["auctions"][DAYS[-1]]["matches"] = [["09:25:00", 2, 1.0]]
    sources = MinuteSources(configured_settings.research.data, None, None)

    async def tdx(symbol: str, days: list[str], wanted: list[str], **kwargs: str) -> dict:
        assert TODAY not in days
        assert wanted == grid("14:57")
        batch = frozen(days, wanted)
        batch["auctions"][DAYS[-1]]["matches"] = [("09:25:00", 2, 1.0)]
        return batch

    monkeypatch.setattr(sources, "tdx", tdx)
    data = await expand_minutes(sources, evidence, DAYS[-2:], [], swing=ranges)
    assert list(data["sessions"][TODAY]) == times
    windows = historical_windows(data, TODAY, DAYS[-2:], times)
    series = history()
    series.observations[DAYS[-2]] = [observation(DAYS[-2], 20000)]
    series.observations[DAYS[-2]][0].fetched_at = datetime.fromisoformat(
        DAYS[-1] + "T14:00:00+08:00"
    )
    result = turnover_report(data, windows, series, CALENDAR, [], ranges, confirm)["as_of"]
    assert result["windows"]["since_open"]["samples"][DAYS[-1]]["turnover_pct"] == 30
    swing = result["swing"]
    assert swing["trading_days"] == 3 and swing["change_pct"] == 0
    assert swing["turnover_pct"] == 5 + 237 / 2 + 30
    del data["sessions"][DAYS[-1]]["13:12"]
    result = turnover_report(data, windows, series, CALENDAR, [], ranges, confirm)["as_of"]
    assert result["swing"]["turnover_pct"] is None
    assert result["swing"]["segments"][DAYS[-1]]["missing"] == ["13:12"]
    same = swing_window(CALENDAR, SYMBOL, cutoff, times, TODAY + "T09:46", confirm)
    assert same is not None
    result = turnover_report(data, windows, series, CALENDAR, [], same.ranges, confirm)["as_of"]
    assert result["swing"]["turnover_pct"] == 15


async def test_cache_revisions_and_partial_retry(
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    requests = Counter()
    days = DAYS[-2:]
    value = 10000

    async def fetch(
        client: httpx.AsyncClient,
        symbol: str,
        batch: list[str],
    ) -> dict[str, ShareObservation]:
        if batch == days[:1] and value == 10000:
            raise ConnectionError("sensitive")
        item = observation(batch[0], value)
        item.fetched_at = NOW
        return {batch[0]: item}

    monkeypatch.setattr("app.providers.fund_shares.fetch_shares", fetch)
    async with httpx.AsyncClient() as client:
        first = await share_history(storage, client, SYMBOL, days, requests, False)
        assert "sensitive" not in first.gaps[days[0]]
        value = 20000
        second = await share_history(storage, client, SYMBOL, days, requests, False)
        assert requests["fund_shares_http"] == 3 and not second.gaps
        third = await share_history(storage, client, SYMBOL, days, requests, True)
        assert [v.shares for v in third.observations[days[1]]] == [10000, 20000]
        assert len(third.observations[days[0]]) == 1


async def test_close_disclosure_preserves_rows_and_seeds_next_session(
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    day = DAYS[-1]

    async def fetch(
        client: httpx.AsyncClient,
        symbol: str,
        batch: list[str],
    ) -> dict[str, ShareObservation]:
        if batch == [day]:
            return {day: observation(day)}
        return {}

    def margin(symbol: str, days: list[str]) -> dict:
        return {d: {"status": "not_disclosed"} for d in days}

    monkeypatch.setattr("app.providers.fund_shares.fetch_shares", fetch)
    monkeypatch.setattr("app.providers.volume_price_supplemental._fetch_margin_sync", margin)
    async with httpx.AsyncClient() as client:
        sources = SupplementalSources(settings.data, client, storage)
        data = await sources.fetch_exchange_disclosures(SYMBOL, DAYS[-2:])
        assert data["fund_shares"][DAYS[-2]]["status"] == "not_disclosed"
        info = data["fund_shares"][day]
        assert info["status"] == "ready"
        assert info["rows"][0]["统计日期"] == day
        assert info["rows"][0]["基金份额"] == "10000"
        assert data["margin"][day]["status"] == "not_disclosed"
        monkeypatch.setattr("app.providers.fund_shares.fetch_shares", unavailable)
        series = await share_history(storage, client, SYMBOL, [day], Counter(), True)
        assert day in series.gaps
        assert series.observations[day][0].shares == 10000


async def unavailable(
    client: httpx.AsyncClient,
    symbol: str,
    batch: list[str],
) -> dict[str, ShareObservation]:
    raise ConnectionError("offline")
