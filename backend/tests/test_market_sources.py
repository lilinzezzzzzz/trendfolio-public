"""使用隔离配置和合成响应验证行情来源选择，不请求真实行情。"""

import hashlib
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import ValidationError

from app.config import PROJECT_ROOT, SHANGHAI, load_settings
from app.errors import DomainError
from app.providers import akshare_worker, session_worker
from app.providers.market import MarketDataProvider
from tests.helpers import read_config, save_config, write_config


@pytest.fixture
def quote_time(monkeypatch):
    now = datetime(2026, 10, 26, 11, 40, tzinfo=SHANGHAI)

    class SyntheticClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr("app.providers.market.datetime", SyntheticClock)
    monkeypatch.setattr("app.providers.session_worker.datetime", SyntheticClock)
    return now


def source_settings(tmp_path, **changes):
    path = write_config(tmp_path)
    config = read_config(path)
    for section, values in changes.items():
        if section == "sources":
            for source, connection in values.items():
                config["research"]["data"]["sources"][source].update(connection)
        else:
            config["research"]["data"][section].update(values)
    save_config(path, config)
    return load_settings(path).research.data


@pytest.mark.parametrize(
    "changes",
    [
        {"daily": {"source": "unimplemented"}},
        {"daily": {"source": "sina"}},
        {"intraday": {"source": "tdx"}},
        {"intraday": {"source": "unimplemented"}},
        {"intraday": {"fallback_source": "tdx"}},
        {"intraday": {"fallback_source": "eastmoney"}},
        {"intraday": {"source": "sina", "fallback_source": "sina"}},
        {"sources": {"eastmoney": {"daily_interface": "fund_etf_hist_sina"}}},
        {"sources": {"eastmoney": {"daily_interface": "__dict__"}}},
        {"sources": {"eastmoney": {"intraday_interface": "hq_quote"}}},
        {"sources": {"sina": {"interface": "fund_etf_hist_min_em"}}},
        {"sources": {"tdx": {"interface": "fund_etf_hist_em"}}},
        {"sources": {"hithink": {"base_url": "https://synthetic.invalid"}}},
        {"sources": {"hithink": {"credentials_file": "relative/credentials.env"}}},
        {"sources": {"hithink": {"credentials_file": "configs/../frontend/app.credentials.toml"}}},
        {"sources": {"hithink": {"api_key": "synthetic-key"}}},
        {"sources": {"hithink": {"timeout_seconds": 0}}},
        {"sources": {"sina": {"url_template": "http://synthetic.test/list={symbol}"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/list=sh000000"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/{symbol}/{symbol}"}}},
        {"sources": {"sina": {"url_template": "https://{symbol}.test/quote"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/{symbol}/{unknown}"}}},
        {"sources": {"sina": {"url_template": "https://user:secret@synthetic.test/{symbol}"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/{symbol}?token=synthetic"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/{symbol}#fragment"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test:invalid/{symbol}"}}},
        {"sources": {"sina": {"url_template": "https:///quote/{symbol}"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/\x00{symbol}"}}},
        {"sources": {"sina": {"url_template": "https://synthetic.test/\n{symbol}"}}},
        {"sources": {"sina": {"referer": "https://user:secret@synthetic.test/"}}},
        {"sources": {"sina": {"referer": 123}}},
        {"daily": {"unknown_source_option": "unsupported"}},
        {"daily": {"timeout_seconds": 0}},
        {"intraday": {"timeout_seconds": 0}},
        {"sources": {"eastmoney": {"timeout_seconds": 0}}},
    ],
)
def test_unsupported_or_inconsistent_sources_fail_configuration_loading(tmp_path, changes):
    with pytest.raises(ValidationError):
        source_settings(tmp_path, **changes)


@pytest.mark.parametrize("old_version", [1, 2, 3, 4, 5])
def test_old_configuration_requires_explicit_upgrade(tmp_path, old_version):
    path = write_config(tmp_path)
    config = read_config(path)
    config["research"]["version"] = old_version
    save_config(path, config)
    with pytest.raises(ValidationError) as error:
        load_settings(path)
    assert any(item["loc"] == ("research", "version") for item in error.value.errors())


async def test_daily_interface_is_passed_from_toml_to_worker(tmp_path):
    settings = source_settings(
        tmp_path,
        daily={"source": "eastmoney", "history_lookback_days": 120, "timeout_seconds": 12},
    )
    bars = [
        {
            "trade_date": "2026-10-23",
            "adjustment": adjustment,
            "open": "1",
            "high": "1.1",
            "low": "0.9",
            "close": "1",
            "volume": "100",
        }
        for adjustment in ("raw", "qfq")
    ]
    runner = AsyncMock(
        return_value=CompletedProcess(
            [], 0, json.dumps({"source": "synthetic-only", "bars": bars}), ""
        )
    )
    now = datetime(2026, 10, 26, 8, 45, tzinfo=SHANGHAI)
    result = await MarketDataProvider(settings, runner).daily("515880", now)
    command, timeout = runner.call_args.args
    assert command[1:] == [
        "-m",
        "app.providers.akshare_worker",
        "515880",
        "20260627",
        "20261025",
        "--interface",
        "fund_etf_hist_em",
    ]
    assert timeout == 12
    assert {bar.adjustment for bar in result.bars} == {"raw", "qfq"}


class SyntheticFrame:
    empty = False

    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, *, orient):
        assert orient == "records"
        return self.rows


def test_daily_worker_calls_selected_interface_for_both_adjustments(monkeypatch, capsys):
    fetch = Mock(
        return_value=SyntheticFrame(
            [{"日期": "2026-10-23", "开盘": 1, "最高": 1.1, "最低": 0.9, "收盘": 1, "成交量": 100}]
        )
    )
    monkeypatch.setitem(
        sys.modules, "akshare", SimpleNamespace(__version__="synthetic", fund_etf_hist_em=fetch)
    )
    monkeypatch.setattr(
        sys, "argv", ["worker", "515880", "20260627", "20261025", "--interface", "fund_etf_hist_em"]
    )
    akshare_worker.main()
    result = json.loads(capsys.readouterr().out)
    assert result["source"] == "akshare:synthetic:eastmoney:fund_etf_hist_em"
    assert [bar["adjustment"] for bar in result["bars"]] == ["raw", "qfq"]
    assert [call.kwargs["adjust"] for call in fetch.call_args_list] == ["", "qfq"]
    assert all(call.kwargs["period"] == "daily" for call in fetch.call_args_list)


def test_minute_worker_calls_selected_interface_and_preserves_timestamp_kind(
    monkeypatch, capsys, quote_time
):
    fetch = Mock(return_value=SyntheticFrame([{"时间": "2026-10-26 11:30:00", "收盘": 1}]))
    monkeypatch.setitem(
        sys.modules, "akshare", SimpleNamespace(__version__="synthetic", fund_etf_hist_min_em=fetch)
    )
    monkeypatch.setattr(
        sys, "argv", ["worker", "515880", "2026-10-26", "--interface", "fund_etf_hist_min_em"]
    )
    session_worker.main()
    result = json.loads(capsys.readouterr().out)
    assert result["source"] == "akshare:synthetic:eastmoney:fund_etf_hist_min_em:1min"
    assert result["timestamp_kind"] == "minute_bar_end"
    assert result["final_daily_bar"] is False
    assert fetch.call_args.kwargs == {
        "symbol": "515880",
        "period": "1",
        "adjust": "",
        "start_date": "2026-10-26 09:30:00",
        "end_date": "2026-10-26 11:30:00",
    }


@pytest.mark.parametrize(
    "worker,arguments",
    [
        (akshare_worker, ["515880", "20260627", "20261025"]),
        (session_worker, ["515880", "2026-10-26"]),
    ],
)
def test_worker_rejects_unregistered_interface_before_import(monkeypatch, worker, arguments):
    monkeypatch.setitem(sys.modules, "akshare", None)
    monkeypatch.setattr(sys, "argv", ["worker", *arguments, "--interface", "__dict__"])
    with pytest.raises(SystemExit) as error:
        worker.main()
    assert error.value.code == 2


def sina_body(now):
    fields = ["0"] * 33
    fields[0], fields[3] = "synthetic-only", "1.25"
    fields[30], fields[31], fields[32] = now.date().isoformat(), "11:30:00", "00"
    return f'var hq_str_sh515880="{",".join(fields)}";'


def intercept_quotes(monkeypatch, body):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, content=body.encode("gb18030"))

    client = httpx.AsyncClient
    monkeypatch.setattr(
        "app.providers.market.httpx.AsyncClient",
        lambda **kwargs: client(**kwargs, transport=httpx.MockTransport(handle)),
    )
    return requests


async def test_sina_primary_uses_configured_url_referer_and_never_runs_akshare(
    tmp_path, monkeypatch, quote_time
):
    settings = source_settings(
        tmp_path,
        intraday={"source": "sina", "fallback_source": "none"},
        sources={
            "sina": {
                "url_template": "https://synthetic.test/quote/{symbol}",
                "referer": "https://synthetic.test/funds",
                "timeout_seconds": 7,
            }
        },
    )
    now = quote_time
    requests = intercept_quotes(monkeypatch, sina_body(now))
    runner = AsyncMock(side_effect=AssertionError("Sina primary must not start an AKShare worker"))
    result = await MarketDataProvider(settings, runner).snapshot("515880", now)
    runner.assert_not_awaited()
    assert len(requests) == 1
    assert str(requests[0].url) == "https://synthetic.test/quote/sh515880"
    assert requests[0].headers["Referer"] == "https://synthetic.test/funds"
    assert requests[0].extensions["timeout"]["read"] == 7
    assert result["source"] == "sina:https://synthetic.test/quote/sh515880:raw_quote"
    assert result["timestamp_kind"] == "provider_quote_time"
    assert result["final_daily_bar"] is False


async def test_minute_primary_passes_configured_interface_and_does_not_use_fallback(tmp_path):
    settings = source_settings(tmp_path, intraday={"timeout_seconds": 8})
    now = datetime(2026, 10, 26, 11, 40, tzinfo=SHANGHAI)
    payload = {
        "symbol": "515880",
        "price": "1.25",
        "as_of": now.replace(minute=30).isoformat(),
        "fetched_at": now.isoformat(),
        "adjustment": "raw",
        "final_daily_bar": False,
        "source": "synthetic-minute-only",
        "timestamp_kind": "minute_bar_end",
    }
    runner = AsyncMock(return_value=CompletedProcess([], 0, json.dumps(payload), ""))
    provider = MarketDataProvider(settings, runner)
    provider.sina_snapshot = AsyncMock(
        side_effect=AssertionError("valid primary must not use fallback")
    )
    result = await provider.snapshot("515880", now)
    command, timeout = runner.call_args.args
    assert command[-2:] == ["--interface", "fund_etf_hist_min_em"]
    assert timeout == 8
    assert result["timestamp_kind"] == "minute_bar_end"
    provider.sina_snapshot.assert_not_awaited()


async def test_fallback_uses_configured_endpoint_after_primary_failure(
    tmp_path, monkeypatch, quote_time
):
    settings = source_settings(
        tmp_path, sources={"sina": {"url_template": "https://synthetic.test/fallback/{symbol}"}}
    )
    now = quote_time
    requests = intercept_quotes(monkeypatch, sina_body(now))
    runner = AsyncMock(side_effect=TimeoutError("synthetic timeout"))
    result = await MarketDataProvider(settings, runner).snapshot("515880", now)
    assert len(requests) == 1
    assert str(requests[0].url) == "https://synthetic.test/fallback/sh515880"
    assert "eastmoney" in result["collection_notes"][0]
    assert "synthetic timeout" in result["collection_notes"][0]


@pytest.mark.parametrize("use_sina_primary", [False, True])
async def test_stale_quote_is_rejected_for_primary_and_fallback(
    tmp_path, monkeypatch, use_sina_primary, quote_time
):
    changes = (
        {"intraday": {"source": "sina", "fallback_source": "none"}} if use_sina_primary else {}
    )
    settings = source_settings(tmp_path, **changes)
    now = quote_time
    intercept_quotes(monkeypatch, sina_body(now - timedelta(days=1)))
    with pytest.raises(DomainError, match="日期或时间窗口"):
        await MarketDataProvider(settings, AsyncMock(side_effect=TimeoutError())).snapshot(
            "515880", now
        )


def test_explicit_default_daily_interface_keeps_existing_batch_fingerprint(tmp_path):
    settings = source_settings(tmp_path, daily={"source": "eastmoney"})
    legacy = {"provider": "akshare", "history_lookback_days": settings.daily.history_lookback_days}
    assert (
        settings.daily_request_fingerprint()
        == hashlib.sha256(json.dumps(legacy, sort_keys=True).encode()).hexdigest()
    )


async def test_sina_primary_can_use_eastmoney_as_explicit_fallback(tmp_path):
    settings = source_settings(
        tmp_path, intraday={"source": "sina", "fallback_source": "eastmoney"}
    )
    now = datetime(2026, 10, 26, 11, 40, tzinfo=SHANGHAI)
    payload = {
        "symbol": "515880",
        "price": "1.25",
        "as_of": now.replace(minute=30).isoformat(),
        "fetched_at": now.isoformat(),
        "adjustment": "raw",
        "final_daily_bar": False,
        "source": "synthetic-eastmoney-minute",
        "timestamp_kind": "minute_bar_end",
    }
    runner = AsyncMock(return_value=CompletedProcess([], 0, json.dumps(payload), ""))
    provider = MarketDataProvider(settings, runner)
    provider.sina_snapshot = AsyncMock(side_effect=DomainError("synthetic stale Sina"))
    result = await provider.snapshot("515880", now)
    assert result["source"] == payload["source"]
    assert "sina" in result["collection_notes"][0]
    assert "改用 eastmoney" in result["collection_notes"][0]
    assert runner.await_args.args[0][-1] == settings.sources.eastmoney.intraday_interface
    provider.sina_snapshot.assert_awaited_once()


async def test_snapshot_total_budget_covers_primary_and_fallback(tmp_path):
    import asyncio

    settings = source_settings(tmp_path, intraday={"timeout_seconds": 5})
    now = datetime(2026, 10, 26, 11, 40, tzinfo=SHANGHAI)
    cancelled = []

    async def primary(*args):
        await asyncio.sleep(3)
        raise TimeoutError("synthetic source timeout")

    async def fallback(*args):
        try:
            await asyncio.sleep(3)
        finally:
            cancelled.append(True)

    provider = MarketDataProvider(settings, AsyncMock(side_effect=primary))
    provider.sina_snapshot = AsyncMock(side_effect=fallback)
    with pytest.raises(DomainError, match="总预算"):
        await asyncio.wait_for(provider.snapshot("515880", now), 7)
    assert cancelled == [True]
    provider.sina_snapshot.assert_awaited_once()


async def test_cancelling_manual_snapshot_does_not_start_fallback(tmp_path):
    import asyncio

    settings = source_settings(tmp_path)
    provider = MarketDataProvider(settings, AsyncMock(side_effect=asyncio.CancelledError()))
    provider.sina_snapshot = AsyncMock()
    with pytest.raises(asyncio.CancelledError):
        await provider.snapshot("515880", datetime(2026, 10, 26, 11, 40, tzinfo=SHANGHAI))
    provider.sina_snapshot.assert_not_awaited()


@pytest.mark.parametrize(
    "field",
    [
        "provider",
        "daily_interface",
        "intraday_provider",
        "intraday_interface",
        "daily_timeout_seconds",
        "sina_quote_url",
        "tdx",
    ],
)
def test_flat_v4_fields_are_rejected(tmp_path, field):
    path = write_config(tmp_path)
    config = read_config(path)
    config["research"]["data"][field] = "synthetic-obsolete-value"
    save_config(path, config)
    with pytest.raises(ValidationError, match="Extra inputs"):
        load_settings(path)


@pytest.mark.parametrize(
    "change, daily_changed, snapshot_changed",
    [
        ("daily_source", True, False),
        ("daily_window", True, False),
        ("daily_retry", False, False),
        ("snapshot_source", False, True),
        ("snapshot_fallback", False, True),
        ("sina_url", False, True),
        ("tdx_node", True, False),
    ],
)
def test_daily_and_snapshot_request_identities_are_independent(
    tmp_path, change, daily_changed, snapshot_changed
):
    settings = source_settings(tmp_path)
    changed = settings.model_copy(deep=True)
    if change == "daily_source":
        changed.daily.source = "eastmoney"
    elif change == "daily_window":
        changed.daily.history_lookback_days += 1
    elif change == "daily_retry":
        changed.daily.max_attempts = 1
    elif change == "snapshot_source":
        changed.intraday.source = "sina"
        changed.intraday.fallback_source = "none"
    elif change == "snapshot_fallback":
        changed.intraday.fallback_source = "none"
    elif change == "sina_url":
        changed.sources.sina.url_template = "https://synthetic.test/{symbol}"
    else:
        changed.sources.tdx.servers[0].host = "192.0.2.10"
    assert (
        changed.daily_request_fingerprint() != settings.daily_request_fingerprint()
    ) == daily_changed
    assert (
        changed.intraday_request_fingerprint() != settings.intraday_request_fingerprint()
    ) == snapshot_changed


def test_hithink_credentials_path_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = source_settings(tmp_path).sources.hithink
    assert settings.credentials_path() == PROJECT_ROOT / "configs" / "app.credentials.toml"
    legacy = source_settings(
        tmp_path, sources={"hithink": {"credentials_file": "~/credentials.env"}}
    )
    assert legacy.sources.hithink.credentials_path() == Path.home() / "credentials.env"


def test_hithink_settings_do_not_require_credentials_or_change_fingerprints(tmp_path):
    path = write_config(tmp_path)
    config = read_config(path)
    config["research"]["data"]["sources"]["hithink"]["enabled"] = True
    config["research"]["data"]["sources"]["hithink"]["credentials_file"] = str(
        tmp_path / "missing.env"
    )
    save_config(path, config)
    current = load_settings(path).research
    assert current.data.sources.hithink.credentials_path() == tmp_path / "missing.env"

    config["research"]["data"]["sources"]["hithink"]["enabled"] = False
    save_config(path, config)
    disabled = load_settings(path).research
    assert current.fingerprint() == disabled.fingerprint()
    assert current.data.daily_request_fingerprint() == disabled.data.daily_request_fingerprint()
    assert (
        current.data.intraday_request_fingerprint() == disabled.data.intraday_request_fingerprint()
    )


def test_unused_source_configuration_does_not_invalidate_active_batches(tmp_path):
    settings = source_settings(tmp_path, intraday={"fallback_source": "none"})
    changed = settings.model_copy(deep=True)
    changed.sources.sina.url_template = "https://synthetic.test/{symbol}"
    assert changed.daily_request_fingerprint() == settings.daily_request_fingerprint()
    assert changed.intraday_request_fingerprint() == settings.intraday_request_fingerprint()


def test_tdx_effective_request_identity_is_stable_across_config_reorganization(tmp_path):
    settings = source_settings(tmp_path)
    request = {
        "provider": "tdx",
        "daily_interface": "tdx_mac_daily",
        "history_lookback_days": settings.daily.history_lookback_days,
        "tdx": settings.sources.tdx.model_dump(exclude={"interface"}),
    }
    assert (
        settings.daily_request_fingerprint()
        == hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    )
