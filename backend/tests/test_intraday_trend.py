"""合成窗口验证跨午休边界、盘中路径与分侧推动分母。"""

from types import SimpleNamespace

import pytest

from app.config import Settings
from app.domain.intraday import price_motion
from app.domain.intraday_trend import intraday_trend, period_minutes
from app.domain.volume_windows import historical_windows
from app.infrastructure.files import FileStorage
from app.providers.volume_price_supplemental import SupplementalSources, summarize_tdx_ticks
from app.services.intraday_ticks import tick_metrics
from app.services.volume_price import compute_recent_windows
from tests.test_intraday_metrics import DAYS, NOW, SYMBOL, TODAY, frozen, grid


def ticks_for(
    times: list[str],
    *,
    skip: str | None = None,
    no_sells: bool = False,
    unknown: str | None = None,
) -> dict:
    records = [
        SimpleNamespace(time=t + ":00", price=1, vol=lots, bs_flag=flag)
        for t in times
        if t != skip
        for flag, lots in [(0, 2), (1, 1)]
        if not (no_sells and flag == 1)
    ]
    if unknown:
        records.append(SimpleNamespace(time=unknown + ":00", price=1, vol=2, bs_flag=9))
    for stamp, flag in [
        ("09:25:00", 2),
        ("11:30:03", 0),
        ("12:35:00", 1),
        ("14:02:01", 0),
        ("15:00:00", 2),
        ("15:05:00", 5),
    ]:
        records.append(SimpleNamespace(time=stamp, price=1, vol=10000, bs_flag=flag))
    summary = summarize_tdx_ticks(
        records,
        cutoff_time=times[-1] + ":00",
        recent_windows={k: (v[0], v[-1]) for k, v in period_minutes(times).items()},
        include_levels=True,
    )
    return {"current": {**summary, "pages_verified": True}, "previous_close": 0.98}


@pytest.mark.parametrize(
    ("end", "available", "start"),
    [
        ("10:29", 59, None),
        ("10:30", 60, "09:31"),
        ("11:30", 120, "10:31"),
        ("13:59", 59, None),
        ("14:00", 60, "13:01"),
        ("14:02", 62, "13:03"),
    ],
)
def test_hour_window_boundaries(end: str, available: int, start: str | None) -> None:
    times = grid(end)
    data = frozen([*DAYS, TODAY], times)
    result = intraday_trend(data, TODAY, DAYS[-1], times, ticks_for(times))
    assert result["half_minutes"] == available
    recent = compute_recent_windows(data, None, [DAYS[-1], TODAY], times, [])["windows"]["60m"]
    history = historical_windows(data, TODAY, DAYS, times)["60m"]
    motion = price_motion(data, TODAY, times)[-1]
    if not start:
        assert "60m" not in result["periods"]
        assert "quarter_1" not in result["periods"]
        assert recent["available_minutes"] == history["available_minutes"] == available
        assert "reason" in motion
        return
    hour = result["periods"]["60m"]
    assert recent["start_minute"] == history["start_minute"] == hour["start"] == start
    assert hour["volume_shares"] == 6000
    assert hour["yesterday_ratio"] == 1 and hour["vwap"] == 1
    assert hour["buy_cny"] == 12000 and hour["sell_cny"] == 6000
    assert history["periods"]["20d"]["median_volume_shares"] == 6000
    assert history["periods"]["5d"]["percentile_pct"] == 50
    assert motion["minutes"] == 60 and motion["speed"] == 0
    if available == 120:
        assert motion["acceleration"] == 0 and hour["local_ratio"] == 1
    else:
        assert "local_ratio" not in hour and "acceleration" not in motion
        assert "前窗" in hour["local_gap"] and "前窗" in motion["acceleration_gap"]


def test_independent_price_path_and_signed_push() -> None:
    times = grid("14:02")
    data = frozen([TODAY], [*times, "12:05", "14:03", "15:00"])
    rows = data["sessions"][TODAY]
    rows["10:20"]["low"] = 0.8
    rows["10:50"]["high"] = rows["11:00"]["high"] = 1.3
    rows["13:02"]["close"] = 1.02
    rows["14:02"].update(close=1.01, amount=200)
    rows["14:03"]["high"] = rows["12:05"]["high"] = 5
    result = intraday_trend(data, TODAY, None, times, ticks_for(times))
    path = result["path"]
    assert len(path) == 182 and path[120]["minute"] == "13:01"
    assert path[0]["volume_shares"] == path[0]["amount_cny"] == 100
    assert path[-2]["vwap"] == 1
    periods = result["periods"]
    day = periods["since_open"]
    assert day["high_at"] == "10:50" and day["low_at"] == "10:20"
    assert day["from_high_pct"] == pytest.approx(100 * (1.01 / 1.3 - 1))
    assert day["from_low_pct"] == pytest.approx(100 * (1.01 / 0.8 - 1))
    assert day["position_pct"] == pytest.approx(42)
    assert day["from_previous_pct"] == pytest.approx(100 * (1.01 / 0.98 - 1))
    assert day["vwap"] == pytest.approx(18300 / 18200)
    assert day["vwap_delta"] == pytest.approx(100 / 18200)
    assert day["deviation_pct"] == pytest.approx(100 * (1.01 / day["vwap"] - 1))
    assert day["buy_cny"] == 182 * 200 and day["net_amount_cny"] == 182 * 100
    assert day["buy_bp_per_100m_cny"] == pytest.approx(100 * 1e8 / 36400)
    assert day["sell_bp_per_100m_cny"] == pytest.approx(-100 * 1e8 / 18200)
    assert day["bp_per_100m_cny"] == pytest.approx(100 * 1e8 / 18300)
    assert periods["afternoon"]["buy_cny"] == 62 * 200
    assert periods["morning"]["buy_cny"] == 120 * 200
    hour = periods["60m"]
    assert hour["prior_minute"] == "13:02" and hour["p0"] == 1.02
    assert hour["buy_bp_per_100m_cny"] < 0 < hour["sell_bp_per_100m_cny"]
    quarters = [periods[f"quarter_{i}"] for i in range(1, 5)]
    assert [q["end"] for q in quarters] == ["13:17", "13:32", "13:47", "14:02"]
    assert sum(q["net_amount_cny"] for q in quarters) == hour["net_amount_cny"]


def test_gaps_and_unreliable_directions_do_not_spread() -> None:
    times = grid("14:02")
    data = frozen([TODAY], times)
    rows = data["sessions"][TODAY]
    rows["14:02"]["close"] = 1.01
    ticks = ticks_for(times, skip="13:10")
    periods = intraday_trend(data, TODAY, None, times, ticks)["periods"]
    for key in ("60m", "quarter_1", "since_open"):
        assert "13:10" in periods[key]["flow_gap"]
        assert "buy_bp_per_100m_cny" not in periods[key]
        assert periods[key]["vwap"] == 1
    assert periods["quarter_2"]["buy_cny"] == 3000
    assert periods["5m"]["buy_bp_per_100m_cny"] > 0
    ticks = ticks_for(times, unknown="13:06", no_sells=True)
    periods = intraday_trend(data, TODAY, None, times, ticks)["periods"]
    assert "方向" in periods["60m"]["flow_gap"]
    assert periods["5m"]["sell_gap"] == "方向成交额为零"
    assert periods["5m"]["buy_bp_per_100m_cny"] > 0
    ticks["current"]["by_recent_window"]["5m"]["buy"]["amount_cny"] = 0.01
    periods = intraday_trend(data, TODAY, None, times, ticks)["periods"]
    assert "一手" in periods["5m"]["buy_gap"]
    assert "buy_bp_per_100m_cny" not in periods["5m"]
    del rows["13:02"]
    clean = ticks_for(times)
    trend = intraday_trend(data, TODAY, None, times, clean)
    hour = trend["periods"]["60m"]
    assert "前一分钟" in hour["price_gap"]
    assert hour["buy_cny"] == 12000 and hour["vwap"] == 1
    assert "buy_bp_per_100m_cny" not in hour
    recent = compute_recent_windows(data, None, [TODAY], times, [])["windows"]["60m"]
    assert recent["status"] == "partial" and recent["volume_shares"] == 6000
    assert "return_pct" not in recent
    assert "vwap" not in trend["path"][-1]
    assert "13:02" in trend["periods"]["since_open"]["price_gap"]
    del rows["13:10"]
    periods = intraday_trend(data, TODAY, None, times, clean)["periods"]
    assert "13:10" in periods["60m"]["price_gap"]
    assert periods["60m"]["start"] == "13:03" and periods["60m"]["vwap"] is None
    assert periods["15m"]["buy_cny"] == 3000


def test_morning_expansion_survives_lunch_and_flat_prices() -> None:
    times = grid("13:10")
    data = frozen([TODAY], times)
    for minute, row in data["sessions"][TODAY].items():
        row.update(high=1, low=1)
        if "09:36" <= minute <= "09:40":
            row.update(volume=300, amount=300)
    result = intraday_trend(data, TODAY, None, times, {})
    assert result["previous_gap"]
    assert result["periods"]["since_open"]["position_pct"] is None
    assert result["expansions"][0]["start"] == "09:36"
    assert result["expansions"][0]["local_ratio"] == 3
    assert len(result["expansions"]) == 1


async def test_tick_cache_and_previous_close_are_scoped(
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    sources = SupplementalSources(settings.data, None)
    daily = storage.directory / "frozen.json"
    bars = [
        dict(
            trade_date=d, source="tdx", fetched_at="same", open=1, high=2, low=1, close=c, volume=0
        )
        for d, c in [(DAYS[-1], 1.1), (TODAY, 1.9)]
    ]
    series = {k: [dict(b, adjustment=k) for b in bars] for k in ("raw", "qfq")}
    storage.write_json(daily, {"daily_evidence": {SYMBOL: series}})
    evidence = {
        "binding": {"symbol": SYMBOL, "trade_date": TODAY, "slot": "intraday"},
        "continuous_minutes": grid("14:02"),
        "market_evidence_file": str(daily),
    }
    calls = []

    async def ticks(symbol: str, day: str, **kwargs: object) -> dict:
        if day != TODAY:
            raise ConnectionError("历史日独立缺失")
        calls.append(kwargs["cutoff_time"])
        times = evidence["continuous_minutes"]
        assert kwargs["recent_windows"] == {
            k: (v[0], v[-1]) for k, v in period_minutes(times).items()
        }
        return {**ticks_for(times)["current"], "fetched_at": NOW.isoformat()}

    monkeypatch.setattr(sources, "fetch_tdx_ticks", ticks)
    first = await tick_metrics(storage, sources, evidence, DAYS[-1:], [], False)
    assert first["tick_evidence"]["previous_close"] == 1.1
    assert (
        first["tick_evidence"]["current"]["by_recent_window"]["60m"]["buy"]["amount_cny"] == 12000
    )
    assert len(first["flows"]) == 3
    again = await tick_metrics(storage, sources, evidence, DAYS[-1:], [TODAY], False)
    assert again["tick_evidence"]["previous_close"] is None
    assert calls == ["14:02:00"]
    evidence["continuous_minutes"] = grid("14:00")
    await tick_metrics(storage, sources, evidence, DAYS[-1:], [], False)
    await tick_metrics(storage, sources, evidence, DAYS[-1:], [], True)
    assert calls == ["14:02:00", "14:00:00", "14:00:00"]
