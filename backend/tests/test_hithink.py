"""合成同花顺响应，不使用真实凭据或行情。"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from app.composition import create_hithink_service
from app.config import Settings
from app.errors import DomainError
from app.schemas.market import BarInput
from app.services.hithink import HithinkService, compare_prices


@pytest.fixture
def service(configured_settings: Settings, tmp_path: Path) -> HithinkService:
    config = configured_settings.research.data.sources.hithink
    config.enabled = True
    config.retry_backoff_seconds = 0
    config.max_attempts = 2
    config.credentials_file = str(tmp_path / "synthetic.toml")
    config.credentials_path().write_text('[hithink]\napi_key="synthetic-key"')
    return create_hithink_service(configured_settings)


async def test_nav_retry(service: HithinkService, monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = []

    async def send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        **kwargs: object,
    ) -> httpx.Response:
        assert request.headers["X-api-key"] == "synthetic-key"
        assert request.url.path == "/api/fund/performance/nav"
        attempts.append(request.url)
        if len(attempts) == 1:
            return httpx.Response(200, json={"code": 4001, "data": None})
        row = {"nav_date": 1704038400000, "unit_nav": 1.23, "adj_nav": None}
        data = {"timestamp": row["nav_date"], "item": [row]}
        return httpx.Response(200, json={"code": 0, "data": data})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await service.query("nav", "510000.SH")
    assert result["nav_date"] == "2024-01-01"
    assert result["nav"] == {"unit_nav": "1.23", "adj_nav": None}
    assert len(attempts) == 2
    assert "synthetic-key" not in str(result)


@pytest.mark.parametrize(
    ("status", "code", "expected"),
    [(403, 0, "HTTP 403"), (200, 2001, "业务码 2001"), (200, 0, "数据缺失")],
)
async def test_failure(
    service: HithinkService,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    code: int,
    expected: str,
) -> None:
    async def send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        **kwargs: object,
    ) -> httpx.Response:
        data = {"timestamp": None, "item": []}
        return httpx.Response(status, json={"code": code, "data": data, "message": "synthetic-key"})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(DomainError, match=expected) as error:
        await service.query("snapshot", "510000.SH")
    assert "synthetic-key" not in str(error.value)


def test_compare_only_matching_qfq_dates() -> None:
    day = date(2024, 1, 2)
    bar = BarInput.model_validate(
        dict(trade_date=day, adjustment="qfq", open=1, high=2, low=1, close=1, volume=5)
    )
    raw = bar.model_copy(update={"adjustment": "raw"})
    assert not compare_prices({day: bar}, [raw], day, day)["prices_match"]
    assert compare_prices({day: bar}, [bar, raw], day, day)["prices_match"]
    changed = bar.model_copy(update={"close": Decimal(2)})
    assert not compare_prices({day: bar}, [changed], day, day)["prices_match"]


async def test_disabled_and_invalid_target_do_not_read_credentials(service: HithinkService) -> None:
    config = service.provider.settings
    config.credentials_file += ".missing"
    with pytest.raises(DomainError, match="完整场内"):
        await service.query("snapshot", "510000.SZ")
    config.enabled = False
    with pytest.raises(DomainError, match="已关闭"):
        await service.query("snapshot", "510000.SH")
    config.enabled = True
    with pytest.raises(DomainError, match="读取同花顺凭据"):
        await service.query("snapshot", "510000.SH")


async def test_snapshot_identity_and_coverage(
    service: HithinkService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    quote = {
        "thscode": "510000.SH",
        "last_price": 1,
        "prev_price": 1,
        "open_price": None,
        "high_price": None,
        "low_price": None,
        "volume": 0,
        "turnover": None,
    }
    data = {"timestamp": 1704038400000, "item": [quote]}

    async def send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        **kwargs: object,
    ) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": data})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await service.query("snapshot", "510000.SH")
    assert result["snapshot_time"] == "2024-01-01T00:00:00+08:00"
    with pytest.raises(DomainError, match="代码或数量"):
        await service.query("snapshot", "510001.SH")
    data["item"] = [quote, quote]
    with pytest.raises(DomainError, match="代码或数量"):
        await service.query("snapshot", "510000.SH")


async def test_daily_window_and_duplicate_guard(
    service: HithinkService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    duplicate = False

    async def send(
        client: httpx.AsyncClient,
        request: httpx.Request,
        **kwargs: object,
    ) -> httpx.Response:
        params = request.url.params
        end = int(params["end"])
        assert end - int(params["start"]) == 13 * 86400000
        row = {
            "date_ms": end,
            "open_price": 1,
            "high_price": 2,
            "low_price": 1,
            "close_price": 2,
            "volume": 10,
        }
        data = {
            "thscode": params["thscode"],
            "interval": "1d",
            "adjust": None,
            "timestamp": end,
            "item": [row, row] if duplicate else [row],
        }
        return httpx.Response(200, json={"code": 0, "data": data})

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await service.query("daily", "510000.SH")
    assert isinstance(result["bars"], list)
    assert result["bars"][0]["adjustment"] == "qfq"
    duplicate = True
    with pytest.raises(DomainError, match="重复"):
        await service.query("daily", "510000.SH")


@pytest.mark.parametrize(
    ("envelope", "outer", "inner"),
    [
        ({"thscode": "588170.SH"}, {}, {}),
        ({}, {"thscode": "588170.SH"}, {}),
        ({}, {}, {"thscode": "588170.SH"}),
        ({}, {"thscode": "515880.SH"}, {"thscode": "588170.SH"}),
        ({}, {"thscode": "588170.SH"}, {"thscode": "515880.SH"}),
    ],
)
async def test_nav_rejects_conflicting_identity(
    service: HithinkService,
    monkeypatch: pytest.MonkeyPatch,
    envelope: dict[str, str],
    outer: dict[str, str],
    inner: dict[str, str],
) -> None:
    row = {"nav_date": 1704038400000, "unit_nav": 1.23, "adj_nav": None, **inner}
    data = {"timestamp": 1704038400000, "item": [row], **outer}
    send = AsyncMock(return_value=httpx.Response(200, json={"code": 0, "data": data, **envelope}))
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(DomainError, match="代码不符"):
        await service.query("nav", "515880.SH")
    send.assert_awaited_once()


async def test_nav_matching_identity_and_retry_without_error_data(
    service: HithinkService, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = {"thscode": "515880.SH", "nav_date": 1704038400000, "unit_nav": 1.23, "adj_nav": None}
    data = {"thscode": "515880.SH", "timestamp": 1704038400000, "item": [row]}
    send = AsyncMock(
        side_effect=[
            httpx.Response(200, json={"code": 5001}),
            httpx.Response(200, json={"code": 0, "data": data}),
        ]
    )
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = await service.query("nav", "515880.SH")
    assert result["nav"] == {"unit_nav": "1.23", "adj_nav": None}
    assert send.await_count == 2


@pytest.mark.parametrize("fields", [{}, {"data": None}, {"data": []}])
async def test_business_error_precedes_data_validation(
    service: HithinkService, monkeypatch: pytest.MonkeyPatch, fields: dict[str, object]
) -> None:
    send = AsyncMock(return_value=httpx.Response(200, json={"code": 2003, **fields}))
    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(DomainError, match="业务码 2003"):
        await service.query("nav", "515880.SH")
    send.assert_awaited_once()
    send.return_value = httpx.Response(200, json={"code": 0, **fields})
    with pytest.raises(DomainError, match="数据缺失或格式错误"):
        await service.query("nav", "515880.SH")
    assert send.await_count == 2
