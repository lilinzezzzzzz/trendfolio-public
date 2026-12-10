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

    async def fake_tdx(self, symbol, days, times):
        attempts.append(f"tdx:{symbol}")
        assert days == DAYS[-2:]
        self.requests["tdx_minute_page"] += 1
        await asyncio.sleep(0)
        data = synthetic_data(days, times)
        data["source"] = "synthetic-tdx"
        data["sessions"][days[0]][times[0]]["open"] = 1.05
        data["sessions"][days[0]][times[-1]]["close"] = 1.08
        data["sessions"][days[-1]][times[-1]]["close"] = 0.98
        return data

    async def fake(self, secid, days, times, *, trends):
        attempts.append(secid)
        assert secid == "2.950125" and days == DAYS[-1:]
        self.requests["eastmoney_http"] += 1
        await asyncio.sleep(0)
        data = synthetic_data(days, times)
        data["source"] = "synthetic-eastmoney"
        return data

    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", fake_tdx)
    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake)

    async def collect():
        return await collect_window(
            configured_settings, context, "588170", DAY, "midday", None, now=NOW
        )

    first, second = await asyncio.gather(collect(), collect())
    assert {first["cache_hit"], second["cache_hit"]} == {False, True}
    assert sorted(attempts) == ["2.950125", "tdx:588170"]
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

    async def fake_tdx(self, symbol, days, times):
        attempts.append(f"tdx:{symbol}")
        return synthetic_data(days, times)

    async def fake(self, secid, days, times, *, trends):
        attempts.append(secid)
        data = synthetic_data(days, times)
        if secid == "2.950125":
            if index_failure == "request":
                raise ValueError("合成指数请求失败")
            data["sessions"][days[-1]].pop(times[-1])
        return data

    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", fake_tdx)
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
    assert set(attempts) == {"tdx:588170", "2.950125"}
    assert attempts.count("2.950125") == 2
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


async def test_eastmoney_trends2_historical_zero_open_parses_and_switches_to_tdx(
    configured_settings, monkeypatch
):
    from app.providers.volume_price import MinuteSources

    prev_day, cur_day = DAYS[-2], DAYS[-1]
    times = ["09:31", "09:32"]
    lines = [
        f"{prev_day} 09:30,0.000,1.000,1.000,1.000,2,200.00,1.000",
        f"{prev_day} 09:31,0.000,1.010,1.020,0.990,3,303.00,1.005",
        f"{prev_day} 09:32,0.000,1.020,1.030,1.000,4,408.00,1.010",
        f"{cur_day} 09:30,1.020,1.020,1.020,1.020,2,204.00,1.020",
        f"{cur_day} 09:31,1.020,1.030,1.040,1.010,5,515.00,1.025",
        f"{cur_day} 09:32,1.030,1.040,1.050,1.020,5,520.00,1.030",
    ]

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": {"code": "588170", "market": 1, "trends": lines}}

    class FakeClient:
        async def get(self, url, params=None):
            return FakeResp()

    sources = MinuteSources(configured_settings.research.data, FakeClient(), None)
    parsed = await sources.eastmoney("1.588170", [prev_day, cur_day], times, trends=True)
    assert parsed["missing_open_days"] == [prev_day]
    assert parsed["sessions"][prev_day]["09:31"]["open"] is None
    assert parsed["sessions"][cur_day]["09:31"]["open"] == 1.02
    assert parsed["auctions"][prev_day]["close"] == 1.0

    # Verify collect_window prefers tdx directly without calling eastmoney for target
    em_target_calls = 0

    async def fake_em(self, secid, days, obs, *, trends):
        nonlocal em_target_calls
        if secid == "1.588170":
            em_target_calls += 1
            return parsed
        return synthetic_data(days, obs)

    async def fake_tdx(self, symbol, days, obs):
        return synthetic_data(days, obs)

    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake_em)
    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", fake_tdx)
    ctx = {
        "context_version": "c" * 64,
        "calendar": {"sessions": DAYS},
        "research_targets": [{"symbol": "588170"}],
        "market_evidence_file": "synthetic.json",
    }
    res = await collect_window(
        configured_settings, ctx, "588170", DAY, "intraday", "09:32", now=NOW
    )
    assert res["status"] == "ready"
    assert res["results"]["source"] == "tdx:synthetic"
    assert res["data_gate"]["target_gaps"] == []
    assert em_target_calls == 0

    # When tdx fails and trends2 lacks historical open, status MUST be partial and NOT cached
    ctx_partial = {**ctx, "context_version": "b" * 64}

    async def tdx_down(self, symbol, days, obs):
        raise ValueError("合成通达信超时")

    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", tdx_down)
    res2 = await collect_window(
        configured_settings, ctx_partial, "588170", DAY, "intraday", "09:32", now=NOW
    )
    assert res2["status"] == "partial"
    assert not res2["cache_hit"]
    assert res2["results"]["relative_volume"] == pytest.approx(1000 / 700)
    assert res2["results"]["price_comparison"]["windows"][prev_day]["reason"] == "首分钟开盘价缺失"

    # Once tdx recovers, next run without --refresh must fetch cleanly and return ready
    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", fake_tdx)
    res3 = await collect_window(
        configured_settings, ctx_partial, "588170", DAY, "intraday", "09:32", now=NOW
    )
    assert res3["status"] == "ready"
    assert not res3["cache_hit"]
    assert res3["data_gate"]["target_gaps"] == []


async def test_benchmark_minutes_falls_back_to_push2his_trends2_on_kline_failure(
    configured_settings, monkeypatch
):
    calls = []

    async def fake_tdx(self, symbol, days, times):
        return synthetic_data(days, times)

    async def fake_em(self, secid, days, times, *, trends):
        calls.append((secid, trends))
        if secid == "2.950125" and not trends:
            raise ValueError("Server disconnected without sending a response.")
        data = synthetic_data(days, times)
        data["source"] = (
            "https://push2his.eastmoney.com/api/qt/stock/trends2/get"
            if trends
            else "https://push2.eastmoney.com/api/qt/stock/kline/get"
        )
        return data

    monkeypatch.setattr("app.services.volume_price.MinuteSources.tdx", fake_tdx)
    monkeypatch.setattr("app.services.volume_price.MinuteSources.eastmoney", fake_em)
    ctx = {
        "context_version": "d" * 64,
        "calendar": {"sessions": DAYS},
        "research_targets": [{"symbol": "588170"}],
        "market_evidence_file": "synthetic.json",
    }
    res = await collect_window(configured_settings, ctx, "588170", DAY, "midday", None, now=NOW)
    assert res["status"] == "ready"
    assert res["results"]["comparison"] == "2.950125"
    assert res["results"]["aligned_minutes"] == 120
    assert ("2.950125", False) in calls and ("2.950125", True) in calls
    ev = json.loads(Path(res["evidence_file"]).read_text())
    assert ev["comparison"]["fallback_from"] == "push2_kline"
    assert any("已降级至 push2his trends2" in g for g in ev["data_gate"]["comparison_gaps"])


def test_summarize_tdx_ticks_excludes_bs_flag_8_and_separates_bs_flag_5():
    from types import SimpleNamespace

    from app.providers.volume_price_supplemental import summarize_tdx_ticks

    recs = [
        SimpleNamespace(time="09:24:59", price=0.800, vol=5000, bs_flag=8),  # indicative -> skip
        SimpleNamespace(time="09:25:02", price=0.800, vol=100, bs_flag=2),  # open auction
        SimpleNamespace(time="09:31:05", price=0.810, vol=200, bs_flag=0),  # AM buy
        SimpleNamespace(time="10:15:00", price=0.800, vol=100, bs_flag=1),  # AM sell
        SimpleNamespace(time="13:05:00", price=0.820, vol=50, bs_flag=2),  # PM neutral
        SimpleNamespace(time="14:59:59", price=0.820, vol=9000, bs_flag=8),  # indicative -> skip
        SimpleNamespace(time="15:00:03", price=0.820, vol=300, bs_flag=2),  # close auction
        SimpleNamespace(time="15:05:02", price=0.820, vol=40, bs_flag=5),  # after-hours
    ]
    out = summarize_tdx_ticks(recs)
    assert out["excluded_indicative_auction_records"] == 2
    assert out["open_auction"]["shares"] == 10000
    assert out["continuous"]["buy"]["shares"] == 20000
    assert out["continuous"]["sell"]["shares"] == 10000
    assert out["continuous"]["neutral"]["shares"] == 5000
    assert out["continuous"]["net_amount_cny"] == pytest.approx(20000 * 0.81 - 10000 * 0.80)
    assert out["by_session"]["morning"]["buy"]["shares"] == 20000
    assert out["by_session"]["afternoon"]["neutral"]["shares"] == 5000
    assert out["close_auction"]["shares"] == 30000
    assert out["after_hours_fixed_price"]["shares"] == 4000
    assert out["after_hours_fixed_price"]["amount_cny"] == pytest.approx(4000 * 0.82)


def test_parse_tencent_quote_extracts_iopv_spread_and_after_hours():
    from app.providers.volume_price_supplemental import parse_tencent_quote

    fields = [""] * 85
    fields[1] = "合成ETF"
    fields[2] = "588170"
    fields[3] = "0.880"
    fields[4] = "0.813"
    fields[5] = "0.824"
    fields[6] = "100000"
    fields[7] = "60000"
    fields[8] = "40000"
    fields[9], fields[10] = "0.879", "500"
    fields[19], fields[20] = "0.880", "400"
    fields[30] = "20261210111826"
    fields[33], fields[34] = "0.938", "0.811"
    fields[35] = "0.880/100000/86000000"
    fields[58], fields[59] = "2819.0938", "346752"
    fields[78] = "0.8725"
    raw = 'v_sh588170="' + "~".join(fields) + '";'
    parsed = parse_tencent_quote(raw)
    assert parsed["price"] == 0.88
    assert parsed["iopv"] == 0.8725
    assert parsed["premium_pct"] == pytest.approx(0.8596, rel=1e-3)
    assert parsed["relative_spread_pct"] == pytest.approx(0.1137, rel=1e-2)
    assert parsed["after_hours_lots"] == 346752.0
    assert parsed["after_hours_amount_cny"] == pytest.approx(28190938.0)


async def test_collect_supplemental_degrades_gracefully_on_partial_failure(
    configured_settings, monkeypatch, tmp_path
):
    from app.providers.volume_price_supplemental import SupplementalSources
    from app.services.volume_price import collect_supplemental

    async def ok_ticks(self, symbol, day, *, cutoff_time=None):
        return {"source": "tdx:synthetic", "total_records": 10}

    async def fail_ofi(self, secid, day, *, cutoff_minute=None):
        raise ValueError("合成资金流接口断连")

    async def ok_ofd(self, secid, *, limit=10, max_date=None):
        return {"source": "em:synthetic", "max_date": max_date, "klines": []}

    async def ok_quote(self, symbol):
        return {
            "status": "ready",
            "source": "tencent:synthetic",
            "fetched_at": NOW.isoformat(),
            "parsed": {"price": 0.813, "quote_time": "20261127153500"},
        }

    async def partial_disclosures(self, symbol, days):
        return {
            "fund_shares": {DAYS[-1]: {"status": "not_disclosed", "rows": []}},
            "margin": {DAYS[-1]: {"status": "not_disclosed", "rows": []}},
        }

    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", ok_ticks)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_intraday", fail_ofi)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_daily", ok_ofd)
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", ok_quote)
    monkeypatch.setattr(SupplementalSources, "fetch_exchange_disclosures", partial_disclosures)

    ev_path = tmp_path / "evidence.json"
    ev_path.write_text("{}")
    evidence = {
        "request_id": "synthetic-req-1",
        "binding": {
            "symbol": "588170",
            "trade_date": DAYS[-1],
            "slot": "close",
            "cutoff": f"{DAYS[-1]}T15:00:00+08:00",
            "context_version": "a" * 64,
        },
        "data_gate": {"previous_session": DAYS[-2]},
    }
    res = await collect_supplemental(configured_settings, evidence, ev_path)
    assert res["status"] == "partial"
    assert Path(res["supplemental_file"]).is_file()
    assert "tdx_ticks" in res["available_sections"]
    assert "quote_snapshot" in res["available_sections"]
    assert any("order_flow_intraday" in g for g in res["gaps"])
    assert any("fund_shares" in g for g in res["gaps"])
    assert any("margin" in g for g in res["gaps"])


async def test_supplemental_enforces_cutoff_and_prevents_lookahead_bias(
    configured_settings, monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from app.providers.volume_price_supplemental import SupplementalSources, summarize_tdx_ticks
    from app.services.volume_price import collect_supplemental

    # 1. Midday cutoff must exclude afternoon continuous, close auction, and 15:05 after-hours
    recs = [
        SimpleNamespace(time="09:25:02", price=0.800, vol=100, bs_flag=2),
        SimpleNamespace(time="10:00:00", price=0.810, vol=200, bs_flag=0),
        SimpleNamespace(time="13:05:00", price=0.820, vol=300, bs_flag=0),
        SimpleNamespace(time="15:00:03", price=0.820, vol=400, bs_flag=2),
        SimpleNamespace(time="15:05:02", price=0.820, vol=500, bs_flag=5),
    ]
    midday_ticks = summarize_tdx_ticks(recs, cutoff_time="11:30:00")
    assert midday_ticks["continuous"]["buy"]["shares"] == 20000
    assert midday_ticks["by_session"]["afternoon"]["total_shares"] == 0
    assert midday_ticks["close_auction"]["shares"] == 0
    assert midday_ticks["after_hours_fixed_price"]["shares"] == 0

    # 2. Midday collect_supplemental caps daily order flow to previous_session and gates late quote
    seen_max_date = None

    async def ok_ticks(self, symbol, day, *, cutoff_time=None):
        assert cutoff_time == "11:30:00"
        return midday_ticks

    async def ok_ofi(self, secid, day, *, cutoff_minute=None):
        assert cutoff_minute == "11:30"
        return {"source": "em:synthetic", "klines": []}

    async def ok_ofd(self, secid, *, limit=10, max_date=None):
        nonlocal seen_max_date
        seen_max_date = max_date
        raw = [f"{DAYS[-2]},100", f"{DAYS[-1]},999"]
        return {
            "source": "em:synthetic",
            "max_date": max_date,
            "klines": [x for x in raw if max_date is None or x.split(",")[0] <= max_date],
        }

    async def late_quote(self, symbol):
        return {
            "status": "ready",
            "source": "tencent:synthetic",
            "fetched_at": NOW.isoformat(),
            "parsed": {"price": 0.999, "iopv": 0.998, "quote_time": "20261127153500"},
            "raw": "future-raw",
        }

    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", ok_ticks)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_intraday", ok_ofi)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_daily", ok_ofd)
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", late_quote)

    ev_path = tmp_path / "midday" / "evidence.json"
    ev_path.parent.mkdir()
    ev_path.write_text("{}")
    evidence = {
        "request_id": "synthetic-midday",
        "evidence_mode": "当时采集",
        "binding": {
            "symbol": "588170",
            "trade_date": DAYS[-1],
            "slot": "midday",
            "cutoff": f"{DAYS[-1]}T11:30:00+08:00",
            "context_version": "a" * 64,
        },
        "data_gate": {"previous_session": DAYS[-2]},
    }
    res = await collect_supplemental(configured_settings, evidence, ev_path)
    assert seen_max_date == DAYS[-2]
    saved = json.loads(Path(res["supplemental_file"]).read_text())
    assert saved["order_flow_daily"]["klines"] == [f"{DAYS[-2]},100"]
    assert saved["quote_snapshot"]["status"] == "after_cutoff"
    assert "parsed" not in saved["quote_snapshot"]
    assert "raw" not in saved["quote_snapshot"]
    assert "quote_snapshot" not in res["available_sections"]
    assert any("quote_snapshot" in g for g in res["gaps"])

    # 3. Historical reconstruction ("事后重建") skips live quote fetch altogether
    quote_called = 0

    async def should_not_call_quote(self, symbol):
        nonlocal quote_called
        quote_called += 1
        return await late_quote(self, symbol)

    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", should_not_call_quote)
    ev_path2 = tmp_path / "hist" / "evidence.json"
    ev_path2.parent.mkdir()
    ev_path2.write_text("{}")
    hist_evidence = {**evidence, "evidence_mode": "事后重建"}
    res_hist = await collect_supplemental(configured_settings, hist_evidence, ev_path2)
    assert quote_called == 0
    saved_hist = json.loads(Path(res_hist["supplemental_file"]).read_text())
    assert saved_hist["quote_snapshot"]["status"] == "after_cutoff"


async def test_collect_supplemental_reuses_existing_frozen_file_without_overwrite(
    configured_settings, monkeypatch, tmp_path
):
    from app.providers.volume_price_supplemental import SupplementalSources
    from app.services.volume_price import collect_supplemental

    calls = 0

    async def ok_ticks(self, symbol, day, *, cutoff_time=None):
        nonlocal calls
        calls += 1
        return {"source": "tdx:synthetic", "total_records": 5}

    async def ok_ofi(self, secid, day, *, cutoff_minute=None):
        return {"source": "em:synthetic", "klines": []}

    async def ok_ofd(self, secid, *, limit=10, max_date=None):
        return {"source": "em:synthetic", "max_date": max_date, "klines": []}

    async def ok_quote(self, symbol):
        return {
            "status": "ready",
            "source": "tencent:synthetic",
            "fetched_at": NOW.isoformat(),
            "parsed": {"price": 0.813, "quote_time": "20261127150000"},
        }

    async def ok_disclosures(self, symbol, days):
        return {
            "fund_shares": {DAYS[-1]: {"status": "ready", "rows": [{"基金份额": "100"}]}},
            "margin": {DAYS[-1]: {"status": "ready", "rows": [{"融资余额": 100}]}},
        }

    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", ok_ticks)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_intraday", ok_ofi)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_daily", ok_ofd)
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", ok_quote)
    monkeypatch.setattr(SupplementalSources, "fetch_exchange_disclosures", ok_disclosures)

    ev_path = tmp_path / "evidence.json"
    ev_path.write_text("{}")
    evidence = {
        "request_id": "synthetic-immutable",
        "evidence_mode": "当时采集",
        "binding": {
            "symbol": "588170",
            "trade_date": DAYS[-1],
            "slot": "close",
            "cutoff": f"{DAYS[-1]}T15:00:00+08:00",
            "context_version": "a" * 64,
        },
        "data_gate": {"previous_session": DAYS[-2]},
    }
    first = await collect_supplemental(configured_settings, evidence, ev_path, refresh=False)
    assert first["cache_hit"] is False
    assert first["status"] == "ready"
    assert calls == 1
    original_bytes = Path(first["supplemental_file"]).read_bytes()

    second = await collect_supplemental(configured_settings, evidence, ev_path, refresh=False)
    assert second["cache_hit"] is True
    assert second["supplemental_sha256"] == first["supplemental_sha256"]
    assert calls == 1
    assert Path(second["supplemental_file"]).read_bytes() == original_bytes


def test_classify_volume_ratio_thresholds():
    from app.services.volume_price import classify_volume_ratio

    assert classify_volume_ratio(None) == "待核实"
    assert classify_volume_ratio(0.55) == "显著缩量"
    assert classify_volume_ratio(0.56) == "缩量"
    assert classify_volume_ratio(0.70) == "缩量"
    assert classify_volume_ratio(0.71) == "平量"
    assert classify_volume_ratio(1.29) == "平量"
    assert classify_volume_ratio(1.30) == "放量"
    assert classify_volume_ratio(1.79) == "放量"
    assert classify_volume_ratio(1.80) == "显著放量"


def test_compute_recent_windows_calculates_5m_and_15m_and_respects_lunch_boundary():
    from app.services.volume_price import compute_recent_windows, window_minutes

    prev_day, cur_day = DAYS[-2], DAYS[-1]

    # 1. Early afternoon (13:06): afternoon half has only 6 minutes ->
    #    5m is ready with local_label="不适用" (never crosses lunch to 11:26-11:30),
    #    15m is insufficient_minutes.
    _, times_1306 = window_minutes(
        DAY, "intraday", "13:06", NOW.replace(hour=13, minute=10), "588170"
    )
    target_1306 = synthetic_data([prev_day, cur_day], times_1306)
    comp_1306 = {
        "kind": "index",
        "secid": "2.950125",
        "prices": {
            m: {"open": 100.0, "close": 100.0, "high": 100.5, "low": 99.5} for m in times_1306
        },
    }
    res_1306 = compute_recent_windows(target_1306, comp_1306, [prev_day, cur_day], times_1306, [])
    assert res_1306["half_session"] == "afternoon"
    assert res_1306["available_half_minutes"] == 6
    w15_early = res_1306["windows"]["15m"]
    assert w15_early["status"] == "insufficient_minutes"
    assert w15_early["available_minutes"] == 6
    w5_early = res_1306["windows"]["5m"]
    assert w5_early["status"] == "ready"
    assert w5_early["start_minute"] == "13:02"
    assert w5_early["end_minute"] == "13:06"
    assert w5_early["local_ratio"] is None
    assert w5_early["local_label"] == "不适用"
    assert w5_early["previous_session_ratio"] == pytest.approx(1.0)
    assert w5_early["previous_session_label"] == "平量"

    # 2. Mid-afternoon (13:35): 35 continuous afternoon minutes -> both 15m and 5m ready with
    #    distinct local and previous-session volume ratios and relative strength.
    _, times_1335 = window_minutes(
        DAY, "intraday", "13:35", NOW.replace(hour=13, minute=40), "588170"
    )
    target_1335 = synthetic_data([prev_day, cur_day], times_1335)
    # Customize current afternoon 15m (13:21-13:35) and 5m (13:31-13:35)
    for m in times_1335:
        if "13:06" <= m <= "13:20":
            target_1335["sessions"][cur_day][m]["volume"] = 100
            target_1335["sessions"][cur_day][m]["amount"] = 100.0
        elif "13:21" <= m <= "13:30":
            target_1335["sessions"][cur_day][m]["volume"] = 100
            target_1335["sessions"][cur_day][m]["amount"] = 100.0
        elif "13:31" <= m <= "13:35":
            # 2.0x vs 13:26-13:30 (100 -> 200/min); 15m sum = 2000 vs 1500 (1.333x)
            target_1335["sessions"][cur_day][m]["volume"] = 200
            target_1335["sessions"][cur_day][m]["amount"] = 204.0
            target_1335["sessions"][cur_day][m]["close"] = 1.02
            target_1335["sessions"][cur_day][m]["high"] = 1.03
            target_1335["sessions"][cur_day][m]["low"] = 1.00
            # Set previous session 5m to heavy volume (1000/min) to verify dual-benchmark divergence
            target_1335["sessions"][prev_day][m]["volume"] = 1000
            target_1335["sessions"][prev_day][m]["amount"] = 1000.0
    comp_1335 = {
        "kind": "index",
        "secid": "2.950125",
        "prices": {
            m: {
                "open": 100.0,
                "close": 101.0 if m >= "13:31" else 100.0,
                "high": 101.0,
                "low": 99.5,
            }
            for m in times_1335
        },
    }
    res_1335 = compute_recent_windows(target_1335, comp_1335, [prev_day, cur_day], times_1335, [])
    w15 = res_1335["windows"]["15m"]
    assert w15["status"] == "ready"
    assert w15["start_minute"] == "13:21" and w15["end_minute"] == "13:35"
    assert w15["local_window"] == "13:06-13:20"
    assert w15["local_ratio"] == pytest.approx(2000 / 1500, rel=1e-5)
    assert w15["local_label"] == "放量"
    assert w15["return_pct"] == pytest.approx(2.0)
    assert w15["comparison_return_pct"] == pytest.approx(1.0)
    assert w15["relative_strength_pp"] == pytest.approx(1.0)

    w5 = res_1335["windows"]["5m"]
    assert w5["status"] == "ready"
    assert w5["start_minute"] == "13:31" and w5["end_minute"] == "13:35"
    assert w5["local_window"] == "13:26-13:30"
    assert w5["local_ratio"] == pytest.approx(1000 / 500, rel=1e-5)
    assert w5["local_label"] == "显著放量"
    assert w5["previous_session_ratio"] == pytest.approx(1000 / 5000, rel=1e-5)
    assert w5["previous_session_label"] == "显著缩量"


async def test_supplemental_recent_windows_flow_and_tick_deltas(
    configured_settings, monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from app.providers.volume_price_supplemental import SupplementalSources, summarize_tdx_ticks
    from app.services.volume_price import collect_supplemental, window_minutes

    _, times = window_minutes(DAY, "intraday", "13:20", NOW.replace(hour=13, minute=25), "588170")
    seen_recent_windows = None

    async def ok_ticks(self, symbol, day, *, cutoff_time=None, recent_windows=None):
        nonlocal seen_recent_windows
        seen_recent_windows = recent_windows
        recs = [
            SimpleNamespace(time="13:06:10", price=1.00, vol=100, bs_flag=0),  # 13:07 (in 15m)
            SimpleNamespace(time="13:16:05", price=1.00, vol=200, bs_flag=0),  # 13:17 (in 15m & 5m)
            SimpleNamespace(time="13:19:50", price=1.00, vol=50, bs_flag=1),  # 13:20 (in 15m & 5m)
        ]
        return summarize_tdx_ticks(recs, cutoff_time=cutoff_time, recent_windows=recent_windows)

    async def ok_ofi(self, secid, day, *, cutoff_minute=None):
        return {
            "source": "em:synthetic",
            "klines": [
                f"{day} 13:05,1000.0,-200.0,100.0,400.0,600.0",
                f"{day} 13:15,1500.0,-300.0,150.0,500.0,1000.0",
                f"{day} 13:20,1200.0,-100.0,50.0,450.0,750.0",
            ],
        }

    async def ok_ofd(self, secid, *, limit=10, max_date=None):
        return {"source": "em:synthetic", "max_date": max_date, "klines": []}

    async def ok_quote(self, symbol):
        return {
            "status": "ready",
            "source": "tencent:synthetic",
            "fetched_at": NOW.isoformat(),
            "parsed": {"price": 1.00, "quote_time": "20261127132010"},
        }

    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", ok_ticks)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_intraday", ok_ofi)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_daily", ok_ofd)
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", ok_quote)

    ev_path = tmp_path / "evidence.json"
    ev_path.write_text("{}")
    evidence = {
        "request_id": "synthetic-recent-sup",
        "evidence_mode": "当时采集",
        "continuous_minutes": times,
        "binding": {
            "symbol": "588170",
            "trade_date": DAYS[-1],
            "slot": "intraday",
            "cutoff": f"{DAYS[-1]}T13:20:00+08:00",
            "context_version": "a" * 64,
        },
        "recent_windows": {
            "windows": {
                "15m": {"status": "ready", "start_minute": "13:06", "end_minute": "13:20"},
                "5m": {"status": "ready", "start_minute": "13:16", "end_minute": "13:20"},
            }
        },
        "data_gate": {"previous_session": DAYS[-2]},
    }
    res = await collect_supplemental(configured_settings, evidence, ev_path)
    assert seen_recent_windows == {"15m": ("13:06", "13:20"), "5m": ("13:16", "13:20")}
    rw = res["recent_windows"]
    # Eastmoney deltas: 15m (13:20-13:05) main +200/super +150; 5m (13:20-13:15) -300/-250
    assert rw["15m"]["order_flow"]["status"] == "ready"
    assert rw["15m"]["order_flow"]["main_cny"] == pytest.approx(200.0)
    assert rw["15m"]["order_flow"]["super_cny"] == pytest.approx(150.0)
    assert rw["5m"]["order_flow"]["main_cny"] == pytest.approx(-300.0)
    assert rw["5m"]["order_flow"]["super_cny"] == pytest.approx(-250.0)
    # TDX ticks: 15m net = (100+200-50)*100*1.00 = 25000; 5m net = (200-50)*100*1.00 = 15000
    assert rw["15m"]["tdx_ticks"]["net_amount_cny"] == pytest.approx(25000.0)
    assert rw["5m"]["tdx_ticks"]["net_amount_cny"] == pytest.approx(15000.0)
