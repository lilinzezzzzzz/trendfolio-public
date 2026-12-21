"""合成行情、模拟时钟和本地 HTTP 传输，不连接真实数据源。"""

import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import SHANGHAI, Settings
from app.domain.snapshot_validation import (
    SOURCES,
    STATIC,
    SYMBOLS,
    WINDOWS,
    Attempt,
    Quote,
    Sample,
    analyze,
    minute_labels,
    slots,
    summarize,
)
from app.infrastructure import snapshot_validation as files
from app.providers.snapshot_validation import QuoteFailure, SnapshotSources, decode
from app.providers.volume_price import MinuteSources
from app.services.snapshot_validation import SnapshotValidation, schedule
from entrypoints import snapshot_validation as cli

START = datetime(2026, 12, 21, 10, 15, tzinfo=SHANGHAI)


def sample(index: int, h: str, refs: str, *, stuck: bool = False, window: str = "10:15") -> Sample:
    now = slots(START.date(), window)[index]
    attempts = []
    for source in SOURCES:
        quote = Quote(
            timestamp=now,
            price=Decimal(h if source == "hithink" else refs),
            opening=None,
            previous=Decimal("1"),
            high=None,
            low=None,
            shares=Decimal(100 if stuck and source == "hithink" else 100 + index),
            amount=None,
        )
        attempts.append(
            Attempt(
                source=source,
                started=now,
                received=now + timedelta(milliseconds=50),
                elapsed_ms=50,
                quote=quote,
            )
        )
    return Sample(symbol=SYMBOLS[0], window=window, planned=now, attempts=attempts)


def test_calendar_and_absolute_slots() -> None:
    assert schedule(START - timedelta(days=1), None) == []
    assert schedule(START.replace(month=10, day=1), None) == []
    assert schedule(START.replace(hour=16), None) == []
    assert schedule(START, "09:30") == []
    assert len(schedule(START.replace(hour=8), None)) == 8
    assert sum(len(slots(START.date(), w)) for w in WINDOWS + STATIC) == 303
    assert minute_labels("11:25")[-1] == "11:30"
    assert minute_labels("13:00")[0] == "13:01"


def test_consensus_lag_and_exclusions() -> None:
    rows = [sample(0, "1", "1"), sample(1, "1", "1.002"), sample(2, "1.002", "1.002")]
    stats = analyze(rows)
    assert stats["follow_s"]["p95"] == 5
    assert stats["within_tick_rate"] == 2 / 3
    assert stats["verdict"] == "样本不足"
    rows[2].attempts[1].quote.price = Decimal("1")
    stats = analyze(rows)
    assert stats["unmatched"] == 1
    assert stats["excluded"] == {"reference_disagreement": 1}
    rows[1].attempts[0].started += timedelta(milliseconds=700)
    assert analyze(rows)["excluded"]["unsynchronized"] == 1


def test_stagnation_wrong_date_and_negative_age() -> None:
    rows = [sample(i, "1", "1", stuck=True) for i in range(8)]
    assert len(analyze(rows)["stalls"]) == 1
    rows[1].attempts[0].quote.timestamp -= timedelta(days=1)
    rows[2].attempts[0].quote.timestamp += timedelta(seconds=4)
    stats = analyze(rows)
    assert stats["stalls"] == []
    assert stats["sources"]["hithink"]["errors"] == {"wrong_day": 1, "future": 1}
    assert stats["verdict"] == "不宜作为实时主源"


def synthetic_response(request: httpx.Request, now: datetime) -> httpx.Response:
    code = next(symbol for symbol in SYMBOLS if symbol in str(request.url))
    if request.url.host == "fuyao.aicubes.cn":
        assert request.headers["X-api-key"] == "synthetic-only"
        row = {
            "thscode": code + ".SH",
            "last_price": 1,
            "prev_price": 1,
            "high_price": 1,
            "low_price": 1,
            "open_price": 1,
            "volume": 200,
            "turnover": 200,
        }
        data = {"timestamp": int(now.timestamp() * 1000), "item": [row]}
        return httpx.Response(200, json={"code": 0, "data": data, "message": "synthetic-only"})
    assert "X-api-key" not in request.headers
    if request.url.host == "qt.gtimg.cn":
        fields = [""] * 40
        fields[2:7] = [code, "1", "1", "1", "2"]
        fields[30] = now.strftime("%Y%m%d%H%M%S")
        fields[33:36] = ["1", "1", "1/2/200"]
        return httpx.Response(200, text=f'v_sh{code}="{"~".join(fields)}";')
    assert request.url.host == "hq.sinajs.cn"
    fields = ["1"] * 33
    fields[8:10] = ["200", "200"]
    fields[30:] = [str(now.date()), now.strftime("%H:%M:%S"), "00"]
    return httpx.Response(200, text=f'var hq_str_sh{code}="{",".join(fields)}";')


async def test_mock_day_isolated_capture_and_replay(
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = tmp_path.resolve() / "synthetic"
    monkeypatch.setattr(files, "ROOT", root)
    monkeypatch.setattr(cli, "ROOT", root)
    settings = configured_settings.research
    windows = sorted(WINDOWS + STATIC)
    now = START.replace(hour=9, minute=29)
    archive = files.ValidationArchive.create(settings.storage, now, windows, "synthetic")
    active = peak = 0

    async def sleep(seconds: float) -> None:
        nonlocal now
        now += timedelta(seconds=seconds)

    async def transport(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.sleep(0)
        active -= 1
        return synthetic_response(request, now)

    minutes = AsyncMock(spec=MinuteSources)
    series = {
        label: {"close": 1.0, "low": 0.99, "high": 1.01}
        for window in windows
        for label in minute_labels(window)
    }
    minute_response = {
        "source": "synthetic",
        "sessions": {str(now.date()): series},
        "fetched_at": now.isoformat(),
    }
    minutes.tdx.return_value = minute_response
    minutes.eastmoney.return_value = minute_response
    async with httpx.AsyncClient(transport=httpx.MockTransport(transport)) as client:
        sources = SnapshotSources(settings.data, client, minutes, "synthetic-only")
        service = SnapshotValidation(sources, archive, now=lambda: now, sleep=sleep)
        await service.run(windows)
    assert peak == 6
    assert minutes.tdx.await_count == minutes.eastmoney.await_count == 16
    assert len((archive.path / "samples.jsonl").read_text().splitlines()) == 606
    assert sum(1 for _ in (archive.path / "raw").rglob("*.json")) == 1818
    assert cli.report(archive) == 0
    summary = (archive.path / "summary.json").read_bytes()
    assert await cli.run(configured_settings, "report", None, None) == 0
    assert summary == (archive.path / "summary.json").read_bytes()
    for symbol in SYMBOLS:
        result = json.loads(summary)[symbol]
        assert result["consensus"] == result["rounds"] == 300
        assert result["lunch"] == {"timestamp_changed": True, "market_fields_changed": []}
        assert result["missing"] == 0
        assert result["windows"]["15:10"]["minutes"]["15:00"]["close_match"]
        assert result["details"][0]["differences"]["tencent"]["shares"] == "0.0"
        assert result["windows"]["11:35"]["minutes"]["11:30"]["close_match"]
    for path in root.rglob("*"):
        if path.is_file():
            assert b"synthetic-only" not in path.read_bytes()
    assert not settings.storage_path().exists()
    next((archive.path / "raw").rglob("*.json")).write_text("{}")
    with pytest.raises(ValueError, match="报价校验"):
        archive.load()


async def test_throttle_and_identity(configured_settings: Settings) -> None:
    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "30"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(limited)) as client:
        source = SnapshotSources(
            configured_settings.research.data,
            client,
            AsyncMock(spec=MinuteSources),
            "synthetic-only",
        )
        with pytest.raises(QuoteFailure, match="http_429"):
            await source.fetch("hithink", SYMBOLS[0])
        with pytest.raises(QuoteFailure, match="cooldown"):
            await source.fetch("hithink", SYMBOLS[1])
    request = httpx.Request("GET", "https://qt.gtimg.cn/q=sh588170")
    with pytest.raises(QuoteFailure, match="identity"):
        decode("tencent", SYMBOLS[1], synthetic_response(request, START).content)


def test_retry_is_not_first_success_and_missing_minutes_are_unknown() -> None:
    item = sample(0, "1", "1")
    first = item.attempts[0]
    item.attempts.append(first.model_copy(update={"retry": True}))
    first.quote, first.error = None, "timeout"
    stats = summarize(["10:15"], [item], {})[SYMBOLS[0]]
    assert stats["success_rate"] == 0
    assert stats["sources"]["hithink"]["retry_success"] == 1
    assert stats["missing"] == 59
    assert "close_match" not in stats["windows"]["10:15"]["minutes"]["10:16"]


def test_enough_events_and_no_cross_gap_matching() -> None:
    rows = [sample(i, str(1 + i % 2), str(1 + i % 2)) for i in range(60)]
    result = analyze(rows)
    assert result["follow_s"]["count"] == 59
    assert result["follow_s"]["p95"] == 0
    assert result["verdict"] == "观测表现良好"
    rows[1].attempts[0].quote.price = Decimal("1")
    assert analyze(rows)["unmatched"] == 1
    assert analyze([rows[0], rows[1], rows[3]])["follow_s"]["count"] == 0
    assert analyze(rows)["verdict"] != "观测表现良好"


async def test_weekend_guard_before_network(
    configured_settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    weekend = START - timedelta(days=1)
    monkeypatch.setattr(cli, "local_now", lambda: weekend)
    monkeypatch.setattr(cli, "load_hithink_key", lambda _: "synthetic")
    root = tmp_path.resolve() / "synthetic"
    monkeypatch.setattr(cli, "ROOT", root)
    monkeypatch.setattr(files, "ROOT", root)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **_: pytest.fail("unexpected network"))
    assert await cli.run(configured_settings, "check", None, None) == 0
    with pytest.raises(ValueError, match="没有可执行"):
        await cli.run(configured_settings, "validate", None, None)
    assert not root.exists()


async def test_single_retry_and_business_auth_pause(configured_settings: Settings) -> None:
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.host)
        if len(requests) == 1:
            return httpx.Response(503)
        if len(requests) == 2:
            return synthetic_response(request, START)
        return httpx.Response(200, json={"code": 2003, "data": None})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        sources = SnapshotSources(
            configured_settings.research.data,
            client,
            AsyncMock(spec=MinuteSources),
            "synthetic-only",
        )
        service = SnapshotValidation(
            sources,
            AsyncMock(spec=files.ValidationArchive),
            now=lambda: START,
            sleep=AsyncMock(),
        )
        rows = await service._attempts("hithink", "515880", START)
        assert rows[0][0].error == "http_503"
        assert rows[1][0].retry and rows[1][0].quote.price == 1
        with pytest.raises(QuoteFailure, match="business_2003"):
            await sources.fetch("hithink", "515880")
        with pytest.raises(QuoteFailure, match="cooldown"):
            await sources.fetch("hithink", "588170")
        assert len(requests) == 3


def test_paths_reject_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve() / "synthetic"
    root.mkdir()
    monkeypatch.setattr(files, "ROOT", root)
    (root / "linked").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="越界"):
        files.safe(root / "linked" / "output")


def test_known_gap_does_not_look_like_complete_validation() -> None:
    rows = [sample(i, str(1 + i % 2), str(1 + i % 2)) for i in range(60)]
    result = summarize(["10:15"], rows, {})[SYMBOLS[0]]
    assert result["missing_minutes"] == {"tdx": 5, "eastmoney": 5}
    assert result["verdict"] == "分钟证据待补"
    partial = summarize(["10:15", "11:25"], rows, {})[SYMBOLS[0]]
    assert partial["missing"] == 60
    assert partial["verdict"] == "采样未完成"


def test_mismatched_hithink_and_bad_payload_are_not_quotes() -> None:
    request = httpx.Request(
        "GET",
        "https://fuyao.aicubes.cn/api/fund/market/snapshot?thscode=588170.SH",
        headers={"X-api-key": "synthetic-only"},
    )
    response = synthetic_response(request, START)
    with pytest.raises(QuoteFailure, match="identity"):
        decode("hithink", "515880", response.content)
    with pytest.raises(ValueError):
        decode("sina", "515880", b"not-a-quote")


def test_unconfirmed_price_change_is_not_matched_by_later_volume_only() -> None:
    rows = [sample(0, "1", "1"), sample(1, "2", "2"), sample(2, "2", "2")]
    rows[1].attempts[0].quote.shares = Decimal(100)
    stats = analyze(rows)
    assert stats["unmatched"] == 1
    assert stats["follow_s"]["count"] == 0


@pytest.mark.parametrize("window", STATIC)
@pytest.mark.parametrize("dynamic", [False, True])
def test_static_wrong_day_is_visible_in_verdict_and_report(window: str, dynamic: bool) -> None:
    rows = [sample(i, str(1 + i % 2), str(1 + i % 2)) for i in range(60)] if dynamic else []
    windows = ["10:15", window] if dynamic else [window]
    minute_data = {}
    for name in windows:
        bars = {label: {"close": 1, "low": 1, "high": 2} for label in minute_labels(name)}
        minute_data[name] = {SYMBOLS[0]: {"tdx": {"bars": bars}, "eastmoney": {"bars": bars}}}
    point = sample(0, "1", "1", window=window)
    rows.append(point)
    valid = summarize(windows, rows, minute_data)[SYMBOLS[0]]
    assert valid["verdict"] == ("观测表现良好" if dynamic else "样本不足")
    assert valid["static_errors"] == {}
    assert valid["missing_static"] == []
    assert point.attempts[0].quote is not None
    point.attempts[0].quote.timestamp -= timedelta(days=1)
    results = summarize(windows, rows, minute_data)
    item = results[SYMBOLS[0]]
    assert item["verdict"] == "不宜作为实时主源"
    assert item["static_errors"] == {window: {"hithink": {"wrong_day": 1}}}
    assert window not in item["static_checks"]
    for key in ("sources", "follow_s", "success_rate", "rounds", "consensus"):
        assert item[key] == valid[key]
    report = cli.render("synthetic", results)
    assert any(
        window in line and "hithink" in line and "wrong_day" in line for line in report.splitlines()
    )


async def test_auth_without_data_still_enters_cooldown(configured_settings: Settings) -> None:
    calls = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={"code": 2003})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        sources = SnapshotSources(
            configured_settings.research.data, client, AsyncMock(spec=MinuteSources), "synthetic"
        )
        with pytest.raises(QuoteFailure, match="business_2003"):
            await sources.fetch("hithink", SYMBOLS[0])
        with pytest.raises(QuoteFailure, match="cooldown"):
            await sources.fetch("hithink", SYMBOLS[1])
    assert calls == 1


def test_static_reference_failure_and_missing_window_cannot_pass_as_complete() -> None:
    rows = [sample(i, str(1 + i % 2), str(1 + i % 2)) for i in range(60)]
    windows = ["10:15", "11:35"]
    missing = summarize(windows, rows, {})
    assert missing[SYMBOLS[0]]["missing_static"] == ["11:35"]
    assert missing[SYMBOLS[0]]["verdict"] == "采样未完成"
    assert "静态核验漏采：11:35" in cli.render("synthetic", missing)
    point = sample(0, "1", "1", window="11:35")
    point.attempts[1].quote = None
    point.attempts[1].error = "timeout"
    results = summarize(windows, [*rows, point], {})
    assert results[SYMBOLS[0]]["verdict"] == "需复核"
    assert results[SYMBOLS[0]]["success_rate"] == 1
    assert "11:35 静态核验异常：tencent timeout" in cli.render("synthetic", results)


@pytest.mark.parametrize("window", ["11:25", "11:35", "12:59"])
async def test_lunch_evidence_survives_offline_replay(
    configured_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, window: str
) -> None:
    root = tmp_path.resolve() / "synthetic"
    monkeypatch.setattr(files, "ROOT", root)
    monkeypatch.setattr(cli, "ROOT", root)
    settings = configured_settings.research
    archive = files.ValidationArchive.create(settings.storage, START, [window], "synthetic")
    symbol = SYMBOLS[0]
    day = START.date().isoformat()
    bar = dict(open=1, close=1, high=1, low=1, volume=100, amount=100)
    proof = {
        "source": "eastmoney-kline",
        "secid": "1." + symbol,
        "fetched_at": START.replace(hour=13).isoformat(),
        "sessions": {day: {"11:30": bar}},
    }

    def row(hour: int, minute: int) -> SimpleNamespace:
        return SimpleNamespace(
            trading_date=day,
            hour=hour,
            minute=minute,
            open=1,
            close=1,
            high=1,
            low=1,
            vol=100,
            amount=100,
        )

    conn = AsyncMock()
    conn.execute.return_value = [row(9, 31), row(13, 0)]
    monkeypatch.setattr("app.providers.volume_price.TdxConnection", lambda *args: conn)
    async with httpx.AsyncClient() as client:
        minutes = MinuteSources(settings.data, client, archive.storage, refresh=True, bounded=True)
        monkeypatch.setattr(minutes, "_auction", AsyncMock(return_value={}))
        confirm = AsyncMock(return_value=proof)
        monkeypatch.setattr(minutes, "eastmoney", confirm)
        sources = SnapshotSources(settings.data, client, minutes, "synthetic")
        tdx = await sources.bars("tdx", symbol, START.date(), minute_labels(window))
        confirm.assert_awaited_once_with("1." + symbol, [day], ["11:30"], trends=False)
        assert tdx["bars"]["11:30"] == bar
        origin = tdx["tdx_label"]
        assert origin == {
            "tdx_original_label": "13:00",
            "effective_label": "11:30",
            "confirmed_by": "eastmoney",
            "confirmation": proof,
        }
        confirm.return_value = {"sessions": {day: {"11:30": {**bar, "volume": 99}}}}
        mismatch = await sources.bars("tdx", symbol, START.date(), ["11:30"])
        assert "11:30" not in mismatch["bars"] and "tdx_label" not in mismatch
        conn.execute.return_value = [row(9, 31), row(11, 30)]
        native = await sources.bars("tdx", symbol, START.date(), ["11:30"])
        assert native["tdx_label"] == {"tdx_original_label": "11:30", "effective_label": "11:30"}
        other = await sources.bars("tdx", symbol, START.date(), ["09:31"])
        assert "tdx_label" not in other
        assert confirm.await_count == 2

    archive.append(sample(0, "1", "1", window=window), {})
    reference = {"bars": {"11:30": bar}, "source": "eastmoney-trends"}
    archive.save_minutes(window, {symbol: {"tdx": tdx, "eastmoney": reference}})
    assert cli.report(archive) == 0
    summary = archive.path / "summary.json"
    report = archive.path / "report.md"
    saved = summary.read_bytes(), report.read_bytes()
    check = json.loads(saved[0])[symbol]["windows"][window]["minutes"]["11:30"]
    assert check["tdx_label"] == origin and check["close_match"]
    assert f"{window} 窗口：通达信 13:00 → 11:30" in saved[1].decode()
    assert "东方财富" in saved[1].decode() and "非独立" in saved[1].decode()
    assert await cli.run(configured_settings, "report", None, None) == 0
    assert (summary.read_bytes(), report.read_bytes()) == saved
    assert confirm.await_count == 2
    assert not settings.storage_path().exists()
    path = archive.path / "minute-bars" / (window.replace(":", "") + ".json")
    payload = json.loads(path.read_text())
    payload["values"][symbol]["tdx"]["tdx_label"]["confirmation"]["source"] = "changed"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="分钟线校验"):
        archive.load()


def test_legacy_lunch_label_is_unknown_and_never_inferred_from_equal_prices() -> None:
    bars = {"11:30": {"close": 1, "low": 1, "high": 1}}
    tdx: dict[str, object] = {"bars": bars}
    minutes = {"11:35": {SYMBOLS[0]: {"tdx": tdx, "eastmoney": {"bars": bars}}}}
    rows = [sample(0, "1", "1", window="11:35")]
    legacy = summarize(["11:35"], rows, minutes)
    check = legacy[SYMBOLS[0]]["windows"]["11:35"]["minutes"]["11:30"]
    assert check["close_match"] and check["tdx_label"] is None
    assert "标签依据未记录" in cli.render("synthetic", legacy)
    tdx["tdx_label"] = {"tdx_original_label": "11:30", "effective_label": "11:30"}
    native = summarize(["11:35"], rows, minutes)
    assert "通达信原生 11:30 标签" in cli.render("synthetic", native)
    assert native[SYMBOLS[0]]["verdict"] == legacy[SYMBOLS[0]]["verdict"]
