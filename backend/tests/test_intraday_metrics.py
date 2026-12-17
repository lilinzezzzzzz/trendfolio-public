"""合成分钟、分笔、快照及手动证据与浏览器边界。"""

import argparse
import hashlib
import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import workflow_cli
from app.config import SHANGHAI
from app.domain.intraday import flow_ranges, price_motion, volume_phases
from app.domain.trading_windows import history_days, window_minutes
from app.domain.volume_windows import historical_windows
from app.infrastructure.files import FileStorage
from app.infrastructure.volume_price import rules as collection_rules
from app.infrastructure.volume_price.intraday_archive import read_archive
from app.infrastructure.volume_price.minute_cache import MinuteCache
from app.providers.fund_shares import parse_shares
from app.providers.volume_price import MinuteSources
from app.providers.volume_price_supplemental import SupplementalSources, summarize_tdx_ticks
from app.services.historical_volume import expand_minutes
from app.services.intraday_metrics import capture_quote, collect_metrics
from app.services.intraday_ticks import tick_metrics
from app.services.volume_price import VolumeRequest, WindowCollector
from tests.test_volume_price_collection import synthetic_data

SYMBOL = "588170"
DAY = date(2026, 10, 28)
NOW = datetime(2026, 10, 28, 15, 30, tzinfo=SHANGHAI)
TODAY = DAY.isoformat()
SESSIONS = [
    d.isoformat()
    for offset in reversed(range(1, 51))
    if (d := DAY - timedelta(days=offset)).weekday() < 5 and d.day != 8
]
DAYS = SESSIONS[-20:]


def grid(cutoff: str) -> list[str]:
    return window_minutes(DAY, "intraday", cutoff, NOW, SYMBOL)[1]


def frozen(days: list[str], times: list[str]) -> dict:
    return {
        **synthetic_data(days, times),
        "feed": "node",
        "secid": "1." + SYMBOL,
        "source_gaps": {},
    }


def test_same_minutes_and_midrank_without_substitution() -> None:
    context = {"calendar": {"sessions": [*SESSIONS, TODAY, "2026-11-02"]}}
    assert history_days(context, TODAY) == DAYS
    times = grid("13:05")
    data = frozen([*DAYS, TODAY], [*times, "13:00", "13:06", "15:00"])
    for i, day in enumerate(DAYS, 1):
        data["sessions"][day]["13:01"]["volume"] = 100 * i
    data["sessions"][TODAY]["13:01"]["volume"] = 1800
    data["sessions"][DAYS[0]].pop("10:00")
    windows = historical_windows(data, TODAY, DAYS, times)
    assert windows["15m"]["status"] == windows["30m"]["status"] == "insufficient_minutes"
    short = windows["5m"]
    assert short["current"]["volume_shares"] == 2200
    assert short["periods"]["5d"]["median_volume_shares"] == 2200
    assert short["periods"]["20d"]["median_volume_shares"] == 1450
    assert short["periods"]["5d"]["percentile_pct"] == 50
    assert short["periods"]["20d"]["percentile_pct"] == 87.5
    cumulative = windows["since_open"]
    assert cumulative["current"]["volume_shares"] == 14200
    assert cumulative["periods"]["5d"]["relative_volume"] == 1
    assert cumulative["periods"]["20d"]["valid_count"] == 19
    assert cumulative["periods"]["20d"]["relative_volume"] is None
    assert cumulative["samples"][DAYS[0]]["missing"] == ["10:00"]


def test_auction_zero_sparse_and_calendar_shortfall() -> None:
    times = grid("09:35")
    data = frozen([*DAYS, TODAY], times)
    w = historical_windows(data, TODAY, DAYS[-5:], times)["5m"]
    assert w["current"]["volume_shares"] == 500
    assert w["periods"]["5d"]["percentile_pct"] == 50
    assert w["periods"]["20d"]["calendar_shortfall"] == 15
    for day in DAYS:
        for minute in times[1:]:
            data["sessions"][day][minute]["volume"] = 0
    data["auctions"].pop(TODAY)
    w = historical_windows(data, TODAY, DAYS, times)["5m"]
    assert w["periods"]["20d"]["valid_count"] == 0
    assert w["periods"]["5d"]["percentile_pct"] is None
    assert "竞价" in w["current"]["reason"]


async def test_basis_change_and_feed_isolation(monkeypatch, configured_settings) -> None:
    times = grid("10:00")
    evidence = {
        "target": frozen([DAYS[-1], TODAY], times),
        "binding": {"symbol": SYMBOL, "trade_date": TODAY},
        "continuous_minutes": times,
    }
    sources = MinuteSources(configured_settings.research.data, None, None)

    async def wrong_feed(symbol, days, times, *, history_feed):
        assert history_feed == "node" and days == DAYS[-5:-1]
        return {**frozen(days, times), "feed": "another"}

    monkeypatch.setattr(sources, "tdx", wrong_feed)
    data = await expand_minutes(sources, evidence, DAYS, [DAYS[-5]])
    assert "跨份额" in data["source_gaps"][DAYS[-6]]
    assert DAYS[-5] not in data["sessions"]
    assert data["sessions"][DAYS[-1]]
    data = await expand_minutes(sources, evidence, DAYS, None)
    assert len(data["source_gaps"]) == 20 and list(data["sessions"]) == [TODAY]


def test_phase_state_fixed_baseline_recovery_and_gap() -> None:
    times = grid("10:30")
    data = frozen([TODAY], times)
    sequence = [4, 5, 6, 20, 19, 20, 10, 5, 3, 3, 3, 8]
    for i, minute in enumerate(times):
        data["sessions"][TODAY][minute]["volume"] = sequence[i // 5] * 100 + (200 if i == 0 else 0)
    rows = volume_phases(data, TODAY, None, times)
    assert rows[4]["level"] == "高量"
    assert rows[5]["level"] == "持续高量"
    assert rows[6]["high_pullback"] and rows[6]["baseline_ratio"] == 2
    assert rows[7]["level"] == "常量"
    assert rows[8]["baseline_shares"] == 2500
    assert rows[10]["level"] == "持续低量"
    assert rows[11]["level"] == "高量"
    data["sessions"][TODAY].pop(times[24])
    rows = volume_phases(data, TODAY, None, times)
    assert rows[4]["reason"] == "分钟不齐"
    assert rows[5]["local_ratio"] is None and "baseline_ratio" not in rows[7]


def test_motion_and_tick_boundaries() -> None:
    times = grid("13:17")
    data = frozen([TODAY], times)
    data["sessions"][TODAY]["13:12"]["close"] = 1.01
    data["sessions"][TODAY]["13:17"]["close"] = 1.0302
    short, medium, long, hour = price_motion(data, TODAY, times)
    assert hour["minutes"] == 60 and "reason" in hour
    assert short["speed"] == pytest.approx(40)
    assert short["acceleration"] == pytest.approx(4)
    assert short["bp_per_100m_cny"] == pytest.approx(200 * 1e8 / 500)
    assert "acceleration_gap" in medium and "reason" in long
    ranges = flow_ranges(times)
    assert list(ranges.values()) == [("13:03", "13:07"), ("13:08", "13:12"), ("13:13", "13:17")]
    ticks = [
        SimpleNamespace(time=t, price=1, vol=1, bs_flag=flag)
        for t, flag in [
            ("12:30:00", 0),
            ("13:07:00", 0),
            ("13:07:01", 1),
            ("13:12:01", 0),
            ("13:13:01", 8),
            ("13:17:00", 1),
            ("13:17:01", 1),
        ]
    ]
    stats = summarize_tdx_ticks(
        ticks,
        cutoff_time="13:17:00",
        recent_windows=ranges,
        include_levels=True,
    )
    assert stats["levels"] == {"1.0": 400}
    assert list(stats["by_minute"]) == ["13:07", "13:08", "13:13", "13:17"]
    assert stats["by_minute"]["13:07"]["buy_cny"] == 100
    assert stats["by_minute"]["13:08"]["sell_cny"] == 100
    flows = list(stats["by_recent_window"].values())
    assert [r["net_amount_cny"] for r in flows] == [100, -100, 0]
    assert [r["buy_ratio_pct"] for r in flows] == [100, 0, 50]


async def test_preserve_cache_on_disconnect(configured_settings, monkeypatch):
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    times = grid("09:35")
    server = settings.data.sources.tdx.servers[0]
    feed = hashlib.sha256(f"{server.host}:{server.port}".encode()).hexdigest()[:16]
    cache = MinuteCache(storage, feed, SYMBOL)
    data = frozen([DAYS[-1]], times)
    cache.save(
        DAYS[-1],
        times[-1],
        data["sessions"][DAYS[-1]],
        data["auctions"][DAYS[-1]],
        NOW.isoformat(),
        None,
    )

    async def fail(self):
        raise ConnectionError("offline")

    monkeypatch.setattr("app.providers.volume_price.TdxConnection.connect", fail)
    sources = MinuteSources(settings.data, None, storage)
    result = await sources.tdx(SYMBOL, DAYS, times, history_feed=feed)
    assert len(result["source_gaps"]) == 19
    assert list(result["sessions"]) == [DAYS[-1]]
    assert sources.requests == {"tdx_connect": 1}


async def test_opt_in_frozen_cache_and_defaults(configured_settings, monkeypatch, tmp_path):
    root = shutil.copytree(collection_rules.RULES, tmp_path / "rules")
    monkeypatch.setattr(collection_rules, "RULES", root)
    context = {
        "context_version": "a" * 64,
        "calendar": {"sessions": [*SESSIONS, TODAY]},
        "market_evidence_file": "none",
        "research_targets": [{"symbol": SYMBOL}],
    }
    calls = []

    async def tdx(self, symbol, days, times, *, history_feed=None):
        calls.append((days, history_feed))
        self.requests["tdx_minute_page"] += 1
        return frozen(days, times)

    async def benchmark(self, secid, days, times, *, trends):
        return frozen(days, times)

    monkeypatch.setattr(MinuteSources, "tdx", tdx)
    monkeypatch.setattr(MinuteSources, "eastmoney", benchmark)

    request = VolumeRequest(symbol=SYMBOL, day=DAY, slot="intraday", cutoff="10:00", now=NOW)

    async def base():
        return await WindowCollector(configured_settings, context, request).collect()

    first = await base()
    old = Path(first["evidence_file"]).read_bytes()
    assert calls == [([DAYS[-1], TODAY], None)]
    assert "historical_volume" not in first["results"]
    instrument = root / f"instruments/{SYMBOL}.md"
    original = instrument.read_text()
    for hit in (False, True):
        if hit:
            (root / "signals.md").write_text("新判断")
            (root / "templates/intraday.md").write_text("新模板")
        result = await base()
        assert result["cache_hit"]
        assert result["evidence_sha256"] == first["evidence_sha256"]
        assert (result["rule_snapshot"] != first["rule_snapshot"]) is hit
        # 主证据冻结后才发生份额配置变动。本次指标仍使用原口径。
        instrument.write_text(original.replace("2026-07-06", TODAY))
        await collect_metrics(
            configured_settings,
            context,
            result,
            extended=False,
            refresh=False,
            live=False,
        )
        instrument.write_text(original)
        assert result["metrics"]["cache_hit"] is hit
        assert result["external_requests"] == int(not hit)
        assert result["results"]["historical_volume"]["30m"]["status"] == "ready"
    assert calls[1:] == [(DAYS[:-1], "node")]
    assert Path(first["evidence_file"]).read_bytes() == old
    assert (await base())["results"] == first["results"]


async def test_tick_profile_day_cache_price_guard_and_net(configured_settings, monkeypatch):
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    sources = SupplementalSources(settings.data, None)
    daily = storage.directory / "daily.json"
    evidence = {
        "binding": {"symbol": SYMBOL, "trade_date": TODAY},
        "continuous_minutes": grid("10:00"),
        "market_evidence_file": str(daily),
    }
    bars = [
        dict(
            trade_date=d,
            source="tdx",
            fetched_at="batch",
            open=1,
            high=1,
            low=1,
            close=1,
            volume=500,
        )
        for d in DAYS
    ]
    series = {key: [dict(b, adjustment=key) for b in bars] for key in ("raw", "qfq")}
    series["qfq"][0]["close"] = 2
    storage.write_json(daily, {"daily_evidence": {SYMBOL: series}})
    calls = []

    async def ticks(
        symbol,
        day,
        *,
        feed,
        cutoff_time=None,
        recent_windows=None,
        include_close=False,
    ):
        calls.append(day)
        price = 1 if day in DAYS[-3:] else 2
        result = summarize_tdx_ticks(
            [SimpleNamespace(time="09:59:00", price=price, vol=5, bs_flag=0)],
            recent_windows=recent_windows,
            include_levels=True,
        )
        return dict(result, total_records=1, fetched_at=NOW.isoformat(), pages_verified=True)

    monkeypatch.setattr(sources, "fetch_tdx_ticks", ticks)
    first = await tick_metrics(storage, sources, evidence, DAYS, [], False)
    assert first["profiles"][0]["poc_price"] == 1
    assert first["profiles"][0]["value_area_high"] == 2
    assert first["profiles"][1]["valid_count"] == 19
    assert "poc_price" not in first["profiles"][1]
    assert first["flows"][-1]["buy_cny"] == 1000
    assert first["flows"][0]["reason"]
    calls.clear()
    second = await tick_metrics(storage, sources, evidence, DAYS, [DAYS[-4]], False)
    assert second["profiles"][0]["valid_count"] == 4
    assert calls == [TODAY]


async def test_quote_time_and_symbol(configured_settings, monkeypatch):
    settings = configured_settings.research
    storage = FileStorage(settings.storage_path(), settings.storage)
    sources = SupplementalSources(settings.data, None)
    parsed = {
        "symbol": SYMBOL,
        "quote_time": DAY.strftime("%Y%m%d") + "100023",
        "price": 1,
        "iopv": None,
        "premium_pct": None,
        "bid_total_lots": None,
        "ask_total_lots": None,
        "order_book_imbalance_pct": None,
        "bids": [],
        "asks": [],
    }

    async def quote(symbol):
        return {
            "source": "https://qt.gtimg.cn/q=sh" + SYMBOL,
            "status": "ready",
            "parsed": parsed,
            "fetched_at": NOW.isoformat(),
        }

    monkeypatch.setattr(sources, "fetch_quote_snapshot", quote)
    assert await capture_quote(storage, sources, SYMBOL, TODAY) is None
    assert await capture_quote(storage, sources, "515880", TODAY)
    assert not read_archive(storage, "515880", DAY).quotes
    points = read_archive(storage, SYMBOL, DAY).quotes
    assert len(points) == 1 and points[0].quote_time.second == 23
    assert points[0].premium_pct is None


def test_web_scope_cutoff_and_archive(ready):
    path = f"/api/v1/market/{SYMBOL}/intraday"
    assert ready.get(path, params={"trade_date": TODAY}).json()["reports"] == []
    assert (
        ready.get(path.replace(SYMBOL, "599999"), params={"trade_date": TODAY}).status_code >= 400
    )
    result = ready.post(path + "/collect", json={"trade_date": TODAY, "cutoff": "12:30"})
    assert result.status_code == 422
    assert result.json()["code"] == "INVALID_INTRADAY_WINDOW"


def test_web_collect_and_replay_without_leaking_private_evidence(ready, monkeypatch):
    context = {
        "context_version": "a" * 64,
        "calendar": {"sessions": [*SESSIONS, TODAY]},
        "market_evidence_file": "synthetic",
        "research_targets": [{"symbol": SYMBOL}],
    }

    async def select(*args):
        return context

    async def tdx(self, symbol, days, times, *, history_feed=None):
        return frozen(days, times)

    async def benchmark(self, secid, days, times, *, trends):
        return frozen(days, times)

    async def failed_ticks(*args, **kwargs):
        raise ConnectionError("internal provider details")

    async def shares(client, symbol, dates):
        day = dates[0]
        row = {"STAT_DATE": day, "SEC_CODE": symbol, "TOT_VOL": "1"}
        return parse_shares({"result": [row]}, symbol, dates, NOW)

    monkeypatch.setattr("app.providers.fund_shares.fetch_shares", shares)
    monkeypatch.setattr("app.services.intraday.select_context", select)
    monkeypatch.setattr(MinuteSources, "tdx", tdx)
    monkeypatch.setattr(MinuteSources, "eastmoney", benchmark)
    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", failed_ticks)
    path = f"/api/v1/market/{SYMBOL}/intraday"
    request = {
        "trade_date": TODAY,
        "cutoff": "10:45",
        "swing_start": DAYS[-1] + "T14:53",
        "swing_confirmed_at": TODAY + "T09:45",
    }
    invalid = {**request, "swing_confirmed_at": TODAY + "T10:46"}
    rejected = ready.post(path + "/collect", json=invalid)
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "INVALID_INTRADAY_WINDOW"
    result = ready.post(path + "/collect", json=request)
    assert result.status_code == 200
    data = result.json()
    assert "rule_snapshot" not in data
    assert data["status"] == "partial"
    assert data["windows"]["30m"]["periods"]["20d"]["valid_count"] == 20
    assert len(data["flows"]) == 3 and all(row["reason"] for row in data["flows"])
    assert data["trend"]["path"][0]["flow_gap"]
    assert data["trend"]["path"][0]["buy_cny"] is None
    assert data["trend"]["high_retests"] == []
    assert data["motion"][0]["speed"] == 0
    turnover = data["turnover"]
    assert len(turnover["fund_shares"]["observations"]) == 21
    assert turnover["as_of"]["swing"]["turnover_pct"] is None
    assert turnover["retrospective"]["swing"]["turnover_pct"] == 80
    assert turnover["retrospective"]["windows"]["60m"]["current"]["turnover_pct"] == 60
    assert "internal provider" not in result.text and "evidence_file" not in result.text
    loaded = ready.get(path, params={"trade_date": TODAY}).json()
    assert loaded["reports"] == [data]
    assert ready.get(path, params={"trade_date": DAYS[-1]}).json()["reports"] == []

    # 同一窗口临时报价失败，网页提示本次缺口，独立报告仍可按原内容回看。
    async def unavailable(*args, **kwargs):
        raise ConnectionError("synthetic quote failure")

    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", unavailable)
    with (
        patch("app.services.volume_price.datetime", wraps=datetime) as clock,
        patch("app.services.intraday_metrics.datetime", wraps=datetime) as metrics_clock,
    ):
        clock.now.return_value = metrics_clock.now.return_value = NOW.replace(hour=10, minute=45)
        live = ready.post(path + "/collect", json={**request, "cutoff": None})
    assert live.status_code == 200
    assert live.json()["gaps"][-1] == "本次报价快照不可用：ConnectionError"
    replay = ready.get(path, params={"trade_date": TODAY}).json()["reports"]
    assert replay[0]["gaps"] == data["gaps"]


async def test_reject_truncated_tick_pages(configured_settings, monkeypatch):
    settings = configured_settings.research
    server = settings.data.sources.tdx.servers[0]
    feed = hashlib.sha256(f"{server.host}:{server.port}".encode()).hexdigest()[:16]
    sources = SupplementalSources(settings.data, None)

    async def connect(self):
        return None

    async def execute(self, command):
        command.total = 42
        return [SimpleNamespace(time="10:00:00", price=1, vol=1, bs_flag=0)]

    monkeypatch.setattr("app.providers.volume_price_supplemental.TdxConnection.connect", connect)
    monkeypatch.setattr("app.providers.volume_price_supplemental.TdxConnection.execute", execute)
    with pytest.raises(ValueError, match="分笔页数超限"):
        await sources.fetch_tdx_ticks(SYMBOL, TODAY, feed=feed)
    assert sources.requests["tdx_tick_page"] == 8


async def test_minute_pages_are_bounded(configured_settings, monkeypatch):
    sources = MinuteSources(configured_settings.research.data, None, None)
    monkeypatch.setattr("app.providers.volume_price.HISTORY_PAGE_LIMIT", 1)
    monkeypatch.setattr("app.providers.volume_price.PAGE_SIZE", 1)

    async def execute(command):
        return [SimpleNamespace(trading_date=TODAY, hour=10, minute=1)]

    data = await sources._tdx_window(
        SimpleNamespace(execute=execute),
        1,
        SYMBOL,
        DAYS,
        grid("09:40"),
        history=True,
    )
    assert sources.requests["tdx_minute_page"] == 1
    assert all("分页上限" in data["source_gaps"][d] for d in DAYS)


async def test_cli_swing_reuses_metric_ticks_and_never_fetches_live_quotes(
    settings,
    monkeypatch,
    capsys,
):
    context = {
        "context_version": "b" * 64,
        "calendar": {"sessions": [*SESSIONS, TODAY]},
        "market_evidence_file": "synthetic",
        "research_targets": [{"symbol": SYMBOL}],
    }
    calls = []

    async def select(workflow, symbol, cutoff, version):
        assert version == context["context_version"]
        assert cutoff == NOW.replace(hour=10, minute=45)
        return context

    async def minutes(self, symbol, days, times, **kwargs):
        return frozen(days, times)

    async def ticks(self, symbol, day, **kwargs):
        calls.append(day)
        return {"status": "ready", "pages_verified": False, "synthetic": True}

    async def flow(*args, **kwargs):
        return {"klines": []}

    async def shares(*args, **kwargs):
        return {}

    async def unexpected_quote(*args, **kwargs):
        raise AssertionError("历史盘中回放不能采集当前报价")

    monkeypatch.setattr("app.services.intraday.select_context", select)
    monkeypatch.setattr("app.providers.fund_shares.fetch_shares", shares)
    monkeypatch.setattr(MinuteSources, "tdx", minutes)
    monkeypatch.setattr(MinuteSources, "eastmoney", minutes)
    monkeypatch.setattr(SupplementalSources, "fetch_tdx_ticks", ticks)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_intraday", flow)
    monkeypatch.setattr(SupplementalSources, "fetch_order_flow_daily", flow)
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", unexpected_quote)
    args = argparse.Namespace(
        command="volume-price",
        symbol=SYMBOL,
        date=DAY,
        slot="intraday",
        cutoff="10:45",
        refresh=False,
        context_version=context["context_version"],
        swing_start=TODAY + "T09:31",
        swing_confirmed_at=TODAY + "T09:45",
        supplemental=True,
    )
    with patch("app.services.volume_price.datetime", wraps=datetime) as clock:
        clock.now.return_value = NOW
        assert await workflow_cli.run_command(args, settings) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert list(receipt)[-3:] == ["metrics", "supplemental", "quote_replay"]
    snapshot = json.loads(Path(receipt["rule_snapshot"]["file"]).read_text())
    assert snapshot["evidence_sha256"] == receipt["evidence_sha256"]
    assert receipt["metrics"]["status"] == "partial"
    assert receipt["metrics"]["quote_gap"] is None
    assert receipt["quote_replay"]["quotes"] == []
    supplemental = json.loads(Path(receipt["supplemental"]["supplemental_file"]).read_text())
    assert supplemental["quote_snapshot"]["status"] == "after_cutoff"
    assert supplemental["tdx_ticks"]["synthetic"]
    assert calls == [TODAY]
