"""合成行情，只验证手动采集的时间边界、同源量比、缓存和证据绑定。"""

import asyncio
import json
from datetime import date, datetime
from pathlib import Path

import pytest

from app.config import SHANGHAI
from app.services.volume_price import (
    collect_window,
    compare_prices_since_open,
    summarize,
    window_minutes,
)

DAY = date(2026, 11, 27)
NOW = datetime(2026, 11, 27, 15, 45, tzinfo=SHANGHAI)
DAYS = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", DAY.isoformat()]


def synthetic_data(days, times):
    return {
        "source": "tdx:synthetic",
        "fetched_at": NOW.isoformat(),
        "sessions": {
            day: {
                minute: {
                    "open": 1.0,
                    "high": 1.1,
                    "low": 0.9,
                    "close": 1.0,
                    "volume": 300.0 if minute == "09:31" else 100.0,
                    "amount": 300.0 if minute == "09:31" else 100.0,
                }
                for minute in times
            }
            for day in days
        },
        "auctions": {day: {"volume": 200, "amount": 200} for day in days},
    }


def test_session_grid_and_future_minutes():
    _, times = window_minutes(DAY, "midday", None, NOW, "588170")
    assert (len(times), times[0], times[-1]) == (120, "09:31", "11:30")
    assert window_minutes(DAY, "intraday", None, NOW.replace(hour=12), "588170")[1] == times
    end, closing = window_minutes(DAY, "close", None, NOW, "588170")
    assert end.hour == 15 and closing[-1] == "14:57" and "13:00" not in closing
    with pytest.raises(ValueError, match="尚未结束"):
        window_minutes(DAY, "midday", None, NOW.replace(hour=10), "588170")


def test_previous_session_volume_uses_auction_adjusted_window():
    times = ["09:31", "09:32"]
    bars = synthetic_data(DAYS, times)
    bars["sessions"][DAYS[-2]]["09:32"].update(volume=300, amount=300)
    stats = summarize(bars, DAYS, times, [])
    assert stats["windows"][DAYS[-1]]["volume_shares"] == 200
    assert list(stats["windows"]) == DAYS[-2:]
    assert stats["previous_volume_shares"] == 400
    assert stats["relative_volume"] == 0.5
    assert summarize(bars, DAYS, times, [DAYS[-2]])["relative_volume"] == 0.5
    assert summarize(bars, DAYS, times, [DAYS[-1]])["relative_volume"] is None
    del bars["auctions"][DAYS[-1]]
    assert summarize(bars, DAYS, times, [])["relative_volume"] is None


def test_missing_previous_session_does_not_use_older_data():
    times = ["09:31", "09:32"]
    bars = synthetic_data(DAYS, times)
    bars["sessions"][DAYS[-2]].pop("09:32")
    stats = summarize(bars, DAYS, times, [])
    assert stats["windows"][DAYS[-1]]["volume_shares"] == 200
    assert stats["windows"][DAYS[-2]]["missing"] == ["09:32"]
    assert stats["previous_volume_shares"] is None
    assert stats["relative_volume"] is None
    assert summarize(bars, DAYS[-1:], times, [])["relative_volume"] is None


def test_price_comparison_uses_continuous_close_and_preserves_available_day():
    days = DAYS[-2:]
    _, times = window_minutes(DAY, "close", None, NOW, "588170")
    bars = synthetic_data(days, [*times, "15:00"])
    current = bars["sessions"][days[-1]]
    current["15:00"].update(open=1.2, close=1.2, high=1.2, low=1.2)
    bars["sessions"][days[0]].pop("11:30")
    bars["auctions"].clear()

    prices = compare_prices_since_open(bars, days, times)

    assert (prices["first_minute"], prices["last_minute"]) == ("09:31", "14:57")
    assert prices["windows"][days[-1]]["close"] == 1.0
    assert prices["windows"][days[-1]]["high"] == 1.1
    assert prices["windows"][days[0]]["missing"] == ["11:30"]
    assert prices["return_delta_pp"] is None
    assert prices["range_delta_pp"] is None


async def test_concurrent_collection_freezes_once_and_validates_reuse(
    configured_settings, monkeypatch
):
    context = {
        "context_version": "f" * 64,
        "research_targets": [{"symbol": "588170"}],
        "calendar": {"sessions": DAYS},
        "market_evidence_file": "synthetic-calendar.json",
    }
    attempts = []

    async def fake(self, secid, days, times, *, trends):
        attempts.append(secid)
        assert days == (DAYS[-2:] if secid == "1.588170" else DAYS[-1:])
        self.requests["eastmoney_http"] += 1
        await asyncio.sleep(0)
        data = synthetic_data(days, times)
        data["source"] = "synthetic-eastmoney"
        if secid == "1.588170":
            data["sessions"][days[0]][times[0]]["open"] = 1.05
            data["sessions"][days[0]][times[-1]]["close"] = 1.08
            data["sessions"][days[-1]][times[-1]]["close"] = 0.98
        return data

    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake)

    async def collect():
        return await collect_window(
            configured_settings, context, "588170", DAY, "midday", None, now=NOW
        )

    first, second = await asyncio.gather(collect(), collect())
    assert {first["cache_hit"], second["cache_hit"]} == {False, True}
    assert sorted(attempts) == ["1.588170", "2.950125"]
    assert first["results"] == second["results"]
    assert first["evidence_sha256"] == second["evidence_sha256"]
    assert first["results"]["comparison"] == "2.950125"
    assert first["results"]["aligned_minutes"] == 120
    assert first["results"]["previous_session"] == DAYS[-2]
    assert first["results"]["previous_volume_shares"] == 12200
    assert first["results"]["previous_window"]["volume_shares"] == 12200
    prices = first["results"]["price_comparison"]
    assert prices["windows"][DAYS[-2]]["return_pct"] == pytest.approx(2.857143)
    assert prices["windows"][DAYS[-1]]["return_pct"] == -2.0
    assert prices["return_delta_pp"] == pytest.approx(-4.857143)
    assert prices["range_delta_pp"] == pytest.approx(0.952381)
    path = Path(first["evidence_file"])
    saved = json.loads(path.read_text())
    assert saved["price_comparison"] == prices
    assert saved["data_gate"]["comparison_gaps"] == []
    assert saved["binding"]["context_version"] == "f" * 64
    assert saved["binding"]["history_days"] == [DAYS[-2]]
    saved["request_id"] = "synthetic-corruption"
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="校验失败"):
        await collect()


@pytest.mark.parametrize("index_failure", ["request", "missing_minute"])
async def test_588170_preserves_target_data_without_requesting_peer_etfs(
    configured_settings, monkeypatch, index_failure
):
    attempts = []

    async def fake(self, secid, days, times, *, trends):
        attempts.append(secid)
        data = synthetic_data(days, times)
        if secid == "2.950125":
            if index_failure == "request":
                raise ValueError("合成指数请求失败")
            data["sessions"][days[-1]].pop(times[-1])
        return data

    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake)
    context = {
        "context_version": "f" * 64,
        "research_targets": [{"symbol": "588170"}],
        "calendar": {"sessions": DAYS},
        "market_evidence_file": "synthetic-calendar.json",
    }

    receipt = await collect_window(
        configured_settings, context, "588170", DAY, "midday", None, now=NOW
    )
    assert sorted(attempts) == ["1.588170", "2.950125"]
    assert receipt["status"] == "partial"
    assert receipt["results"]["comparison"] is None
    assert receipt["results"]["aligned_minutes"] == 0
    assert receipt["results"]["relative_volume"] == 1
    assert receipt["results"]["last_available_minute"] == "11:30"

    evidence = json.loads(Path(receipt["evidence_file"]).read_text())
    assert evidence["comparison_policy"] == {
        "index_secid": "2.950125",
        "allow_peer_fallback": False,
    }
    reason = (
        "合成指数请求失败"
        if index_failure == "request"
        else "对照分钟覆盖不完整，缺 1 分钟，首个缺口 11:30"
    )
    assert evidence["data_gate"]["comparison_gaps"] == [f"2.950125：{reason}"]
    assert len(evidence["target"]["sessions"][DAY.isoformat()]) == 120


async def test_midday_cache_can_supply_shorter_tdx_windows(configured_settings):
    from app.infrastructure.files import FileStorage
    from app.infrastructure.minute_cache import MinuteCache

    storage = FileStorage(
        configured_settings.research.storage_path(), configured_settings.research.storage
    )
    cache = MinuteCache(storage, "synthetic-feed", "588170")
    times = window_minutes(DAY, "midday", None, NOW, "588170")[1]
    data = synthetic_data([DAY.isoformat()], times)
    cache.save(
        DAY.isoformat(),
        times[-1],
        data["sessions"][DAY.isoformat()],
        data["auctions"][DAY.isoformat()],
        NOW.isoformat(),
        None,
    )
    assert cache.load(DAY.isoformat(), times[:5]) is not None
    assert cache.load(DAY.isoformat(), [*times, "13:01"]) is None
    assert MinuteCache(storage, "other-feed", "588170").load(DAY.isoformat(), times) is None


async def test_missing_minute_yields_partial_not_a_new_close_or_cached_success(
    configured_settings, monkeypatch
):
    calls = []

    async def fake(self, secid, days, times, *, trends):
        data = synthetic_data(days, times)
        calls.append(secid)
        if secid == "1.588170":
            data["sessions"][days[-1]].pop(times[-1])
        return data

    async def unavailable(self, symbol, days, times):
        raise ValueError("合成备用源不可用")

    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake)
    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", unavailable)
    ctx = {
        "context_version": "e" * 64,
        "calendar": {"sessions": DAYS},
        "research_targets": [{"symbol": "588170"}],
        "market_evidence_file": "synthetic.json",
    }
    for _ in range(2):
        item = await collect_window(
            configured_settings, ctx, "588170", DAY, "midday", None, now=NOW
        )
        assert not item["cache_hit"] and item["status"] == "partial"
        assert item["results"]["close"] is None
        assert item["results"]["last_available_minute"] == "11:29"
        assert item["results"]["relative_volume"] is None
        prices = item["results"]["price_comparison"]
        assert prices["windows"][DAY.isoformat()]["missing"] == ["11:30"]
        assert prices["windows"][DAYS[-2]]["return_pct"] == 0.0
        assert prices["return_delta_pp"] is None
    assert calls.count("2.950125") == 2


async def test_historical_collection_selects_a_when_rolling_file_is_b(tmp_path):
    from app.services.volume_price import select_context

    versions = tmp_path / "contexts"
    versions.mkdir()

    def snapshot(version, created):
        value = {
            "context_version": version,
            "generated_at": created,
            "calendar": {"sessions": DAYS},
            "material_inventory": {
                "materials": [
                    {
                        "symbol": "588170",
                        "state": "reusable",
                        "raw": {"last_date": DAYS[-2]},
                        "qfq": {"last_date": DAYS[-2]},
                    }
                ]
            },
        }
        (versions / f"{version}.json").write_text(json.dumps(value))
        return value

    a = snapshot("a" * 64, "2026-11-27T10:00:00+08:00")
    b = snapshot("b" * 64, "2026-11-27T16:00:00+08:00")
    (tmp_path / "current_context.json").write_text(json.dumps(b))

    class Archive:
        def storage_directory(self):
            return tmp_path

        def context_bundle(self, version):
            return json.loads((versions / f"{version}.json").read_text())

    # 过去窗口判定独立于执行测试的机器日期。
    from unittest.mock import patch

    with patch("app.services.volume_price.datetime", wraps=datetime) as clock:
        clock.now.return_value = NOW
        chosen = await select_context(Archive(), "588170", NOW.replace(hour=11, minute=30), None)
    assert chosen == a
