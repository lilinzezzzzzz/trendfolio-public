"""以合成快照验证盘中补充归档、时间边界和来源隔离。"""

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import SHANGHAI, Settings
from app.domain.quote_check import check_quotes
from app.providers.volume_price_supplemental import SupplementalSources
from app.services.volume_price_supplemental import collect_supplemental
from app.utils.hashing import file_sha256

CUTOFF = datetime(2026, 12, 21, 10, 15, tzinfo=SHANGHAI)
NOW = CUTOFF.replace(second=15)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None) -> datetime:
        return NOW.astimezone(tz)


def reference() -> dict:
    return {
        "status": "ready",
        "fetched_at": NOW.isoformat(),
        "parsed": {
            "symbol": "159001",
            "price": 1,
            "volume_lots": 1000,
            "amount_cny": 100000,
            "prev_close": 1,
            "quote_time": "20261221101512",
        },
    }


def quote() -> dict:
    return {
        "thscode": "159001.SZ",
        "last_price": "1.001",
        "volume": "100001",
        "turnover": "100010",
        "high_price": "1.01",
        "low_price": "0.99",
        "prev_price": "1",
        "open_price": "1",
    }


@pytest.mark.parametrize(
    ("changes", "warning"),
    [
        ({"last_price": "1.002"}, "超过一档"),
        ({"volume": None}, "累计成交量缺失"),
        ({"volume": "102000"}, "累计成交量相对腾讯"),
        ({"turnover": "98000"}, "累计成交额相对腾讯"),
        ({"turnover": None}, "累计成交额缺失"),
        ({"prev_price": "0.99"}, "昨收价"),
        ({"high_price": "1.000"}, "高低区间"),
        ({"turnover": "0"}, "零值不一致"),
        ({"prev_price": None}, "昨收价缺失"),
    ],
)
def test_abnormal_fields(changes: dict, warning: str) -> None:
    snapshot = {
        "snapshot_time": NOW.isoformat(),
        "fetched_at": NOW.isoformat(),
        "quote": {**quote(), **changes},
    }
    result = check_quotes(snapshot, reference(), cutoff=CUTOFF, symbol="159001", shares_per_lot=100)
    assert result["status"] == "review"
    assert any(warning in value for value in result["warnings"])


@pytest.mark.parametrize("stamp", ["20261221101509", "20261221101516", "20261220101515"])
def test_no_misaligned_comparison(stamp: str) -> None:
    ref = reference()
    ref["parsed"]["quote_time"] = stamp
    snap = {"snapshot_time": NOW.isoformat(), "fetched_at": NOW.isoformat(), "quote": quote()}
    result = check_quotes(snap, ref, cutoff=CUTOFF, symbol="159001", shares_per_lot=100)
    assert result["status"] == "unavailable"
    assert "differences" not in result


@pytest.mark.parametrize(
    "mode",
    [
        "live",
        "replay",
        "explicit",
        "midday",
        "close",
        "disabled",
        "timeout",
        "wrong_code",
        "lost",
        "bad_time",
        "late",
    ],
)
async def test_supplemental_boundary(
    mode: str,
    configured_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    config = configured_settings.research.data.sources.hithink
    config.enabled = mode != "disabled"
    config.credentials_file = str(tmp_path / "synthetic.toml")
    config.credentials_path().write_text('[hithink]\napi_key="synthetic-key"')
    monkeypatch.setattr("app.services.volume_price_supplemental.datetime", Clock)
    monkeypatch.setattr("app.providers.hithink.datetime", Clock)
    for name in ("fetch_order_flow_intraday", "fetch_order_flow_daily", "fetch_tdx_ticks"):
        monkeypatch.setattr(SupplementalSources, name, AsyncMock(return_value={"status": "ready"}))
    ref = reference()
    if mode == "bad_time":
        ref["parsed"]["quote_time"] = "20261321101512"
    tencent = AsyncMock(return_value=ref)
    if mode == "lost":
        tencent.side_effect = ValueError("合成腾讯失败")
    monkeypatch.setattr(SupplementalSources, "fetch_quote_snapshot", tencent)
    calls = []

    async def send(
        client: httpx.AsyncClient, request: httpx.Request, **kwargs: object
    ) -> httpx.Response:
        calls.append(request.url)
        assert request.url.params["thscode"] == "159001.SZ"
        assert request.headers["X-api-key"] == "synthetic-key"
        if mode == "timeout":
            raise TimeoutError("synthetic-key")
        row = quote()
        if mode == "wrong_code":
            row["thscode"] = "588170.SH"
        data = {"timestamp": int(NOW.timestamp() * 1000), "item": [row]}
        return httpx.Response(200, json={"code": 0, "data": data, "message": "synthetic-key"})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    evidence = {
        "request_id": "synthetic",
        "binding": {
            "symbol": "159001",
            "trade_date": "2026-12-21",
            "slot": mode if mode in ("midday", "close") else "intraday",
            "cutoff": (CUTOFF.replace(minute=11) if mode == "late" else CUTOFF).isoformat(),
            "context_version": "a" * 64,
        },
        "evidence_mode": "事后重建" if mode == "replay" else "当时采集",
        "data_gate": {"previous_session": "2026-12-18"},
    }
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(evidence))
    digest = file_sha256(path)

    async def collect() -> dict:
        return await collect_supplemental(
            configured_settings,
            evidence,
            path,
            evidence_sha256=digest,
            include_disclosures=False,
            live=mode != "explicit",
        )

    result = await collect()
    saved = Path(result["supplemental_file"]).read_text()
    assert "synthetic-key" not in saved
    assert file_sha256(path) == digest
    cached = await collect()
    assert cached == {**result, "cache_hit": True}
    assert tencent.await_count == int(mode != "replay")
    if mode in ("disabled", "replay", "explicit", "close", "midday"):
        assert not calls
        assert "hithink_check" not in result
        return
    if mode == "late":
        assert not calls
        assert result["hithink_check"]["status"] == "unavailable"
        return
    assert len(calls) == 1
    check = result["hithink_check"]
    assert check == json.loads(saved)["hithink_check"]
    if mode == "live":
        assert result["status"] == check["status"] == "ready"
        assert check["differences"]["volume_shares"]["delta"] == "1"
        assert check["differences"]["price"]["delta"] == "0.001"
        assert check["differences"]["amount_cny"]["delta"] == "10"
    else:
        assert result["status"] == "partial"
        assert check["status"] == "unavailable"
        assert "differences" not in check
    if mode == "bad_time":
        assert json.loads(saved)["quote_snapshot"]["status"] == "after_cutoff"
    elif mode != "lost":
        assert json.loads(saved)["quote_snapshot"] == reference()
