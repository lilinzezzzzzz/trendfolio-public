"""合成分笔验证逐分钟方向、试高对照和回放可见时点。"""

from types import SimpleNamespace

import pytest

from app.domain.intraday_trend import intraday_trend, period_minutes
from app.providers.volume_price_supplemental import summarize_tdx_ticks
from app.schemas.intraday import IntradayTrend
from tests.test_intraday_metrics import TODAY, frozen, grid


def _sample(times: list[str]) -> tuple[dict, dict]:
    data = frozen([TODAY], times)
    rows = data["sessions"][TODAY]
    records = []
    highs = [1.01, 1.08, 1.05, 1.02, 1.04, 1.06, 1.03, 1.02]
    buys = [8, 12, 5, 4, 6, 4, 3, 1]
    for minute, high, buy in zip(times[-8:], highs, buys, strict=True):
        rows[minute].update(high=high, close=high - 0.01)
        for flag, lots in enumerate([buy, 4, 1]):
            records.append(SimpleNamespace(time=minute + ":00", price=1, vol=lots, bs_flag=flag))
    summary = summarize_tdx_ticks(
        records,
        cutoff_time=times[-1] + ":00",
        recent_windows={key: (v[0], v[-1]) for key, v in period_minutes(times).items()},
        include_levels=True,
    )
    return data, {"current": {**summary, "pages_verified": True}}


def test_retest_is_visible_only_after_both_follow_up_minutes() -> None:
    times = grid("09:38")
    data, ticks = _sample(times)
    for cutoff in range(1, len(times)):
        partial = intraday_trend(data, TODAY, None, times[:cutoff], ticks)
        assert not partial["high_retests"]
        assert partial["path"][-1]["minute"] == times[cutoff - 1]
    result = intraday_trend(data, TODAY, None, times, ticks)
    trend = IntradayTrend.model_validate(result)
    assert trend.high_retests is not None
    (event,) = trend.high_retests
    assert event["available_at"] == "09:38"
    assert event["first"]["buy_cny_per_minute"] == 1000
    assert event["pullback"]["start"] == "09:33"
    assert event["retest"]["end"] == "09:36"
    assert event["retest"]["buy_cny_per_minute"] == 500
    assert event["follow_up"]["sell_cny_per_minute"] == 400
    assert event["buy_decay_pct"] == pytest.approx(50)
    assert event["high_change_pct"] == pytest.approx(100 * (1.06 / 1.08 - 1))
    assert event["retained_gain_pct"] == pytest.approx(0)
    assert trend.path[0].neutral_cny == 100
    assert trend.path[-1].net_amount_cny == -300
    assert sum(p.buy_cny for p in trend.path if p.buy_cny is not None) == (
        trend.periods["since_open"].buy_cny
    )
    # 增加后续分钟不改写已完成的对照，午后仍可回查上午。
    extended = grid("13:02")
    more = frozen([TODAY], extended)
    more["sessions"][TODAY].update(data["sessions"][TODAY])
    later = intraday_trend(more, TODAY, None, extended, ticks)
    assert later["high_retests"][0] == event
    assert later["path"][:8] == result["path"]


def test_missing_direction_is_local_and_zero_is_not_a_gap() -> None:
    times = grid("09:38")
    data, ticks = _sample(times)
    current = ticks["current"]
    for minute in times[:2]:
        current["by_minute"][minute]["buy_cny"] = 0
    current["uncertain_minutes"] = ["09:37"]
    del current["by_minute"]["09:38"]
    result = intraday_trend(data, TODAY, None, times, ticks)
    (event,) = result["high_retests"]
    assert event["first"]["buy_cny_per_minute"] == 0
    assert event["buy_decay_pct"] is None
    assert event["retest"]["buy_cny_per_minute"] == 500
    assert event["follow_up"]["flow_gap"]
    assert event["follow_up"]["buy_cny_per_minute"] is None
    assert result["path"][-2]["flow_gap"] and result["path"][-1]["flow_gap"]
    assert "sell_cny" not in result["path"][-2]
    assert result["path"][-1]["close"] == 1.01
    current["pages_verified"] = False
    unavailable = intraday_trend(data, TODAY, None, times, ticks)
    assert all(p["flow_gap"] and "buy_cny" not in p for p in unavailable["path"])


def test_no_retest_across_lunch_missing_bars_or_inactive_minutes() -> None:
    for end in ("13:01", "13:04", "13:07"):
        times = grid(end)
        data, ticks = _sample(times)
        assert not intraday_trend(data, TODAY, None, times, ticks)["high_retests"]
    times = grid("09:38")
    data, ticks = _sample(times)
    rows = data["sessions"][TODAY]
    rows["09:34"].update(volume=0, amount=0)
    assert not intraday_trend(data, TODAY, None, times, ticks)["high_retests"]
    del rows["09:34"]
    assert not intraday_trend(data, TODAY, None, times, ticks)["high_retests"]


def test_retest_plateau_and_retained_gain_boundaries() -> None:
    times = grid("09:39")
    data, ticks = _sample(times)
    rows = data["sessions"][TODAY]
    rows["09:31"]["high"] = 1.01
    rows["09:32"]["high"] = rows["09:33"]["high"]
    rows["09:39"]["close"] = 1.0
    event = intraday_trend(data, TODAY, None, times, ticks)["high_retests"][0]
    assert event["first"]["end"] == "09:33"
    assert event["retest_base_close"] == 1.01
    assert event["retained_gain_pct"] == pytest.approx(-20)
    rows["09:35"].update(high=1.06, close=1.06)
    rows["09:34"]["high"] = 1.07
    event = intraday_trend(data, TODAY, None, times, ticks)["high_retests"][0]
    assert event["retained_gain_pct"] is None


def test_legacy_path_has_no_implied_zero_or_retests() -> None:
    times = grid("09:38")
    data, ticks = _sample(times)
    legacy = intraday_trend(data, TODAY, None, times, ticks)
    del legacy["high_retests"]
    for point in legacy["path"]:
        for field in ("buy_cny", "sell_cny", "neutral_cny", "net_amount_cny"):
            del point[field]
    trend = IntradayTrend.model_validate(legacy)
    assert trend.high_retests is None and trend.path[0].buy_cny is None
