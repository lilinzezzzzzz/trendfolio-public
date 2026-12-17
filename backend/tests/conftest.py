from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.application import create_app
from app.composition import create_services
from app.config import SHANGHAI, bind_settings, get_settings
from app.infrastructure.database import create_database_engine
from app.schemas.market import CalendarInput, MarketImport
from app.schemas.portfolio import BaselineInput
from migrations.operations import upgrade_database
from tests.helpers import settings_for
from tests.service_helpers import isolated_service_project


@pytest.fixture(autouse=True)
def configured_settings(tmp_path):
    settings = settings_for(tmp_path / "runtime")
    previous = bind_settings(settings)
    try:
        yield settings
    finally:
        bind_settings(previous)


@pytest.fixture
def settings(configured_settings):
    upgrade_database(configured_settings)
    return configured_settings


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def baseline():
    return {
        "as_of_date": (datetime.now(SHANGHAI).date() - timedelta(days=40)).isoformat(),
        "source": "synthetic-unit-test-only",
        "cash_fen": 1000,
        "positions": [
            {
                "symbol": "515880",
                "name": "测试ETF-A",
                "quantity": 1000,
                "total_cost_fen": 60000,
                "reference_price": "0.5",
            },
            {
                "symbol": "588170",
                "name": "测试ETF-B",
                "quantity": 500,
                "total_cost_fen": 50000,
                "reference_price": "0.75",
            },
        ],
    }


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def ready(client, baseline):
    assert client.post("/api/v1/portfolio/initialize", json=baseline).status_code == 201
    return client


@pytest.fixture
def occurred():
    return (datetime.now(SHANGHAI) - timedelta(days=1)).isoformat()


@pytest.fixture
async def study(settings, monkeypatch):
    engine = create_database_engine(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            await create_services(session, get_settings()).portfolio.initialize(
                BaselineInput.model_validate(
                    {
                        "as_of_date": "2026-01-01",
                        "source": "synthetic-workflow-test-only",
                        "cash_fen": 100000,
                        "positions": [
                            {
                                "symbol": "515880",
                                "name": "合成测试证券",
                                "quantity": 1000,
                                "total_cost_fen": 100000,
                                "reference_price": "1",
                            }
                        ],
                    }
                ),
            )
            days = []
            day = date(2026, 1, 1)
            while day <= date(2026, 12, 31):
                if day.weekday() < 5:
                    days.append(day)
                day += timedelta(days=1)
            await create_services(session, get_settings()).market.save_calendar(
                CalendarInput(
                    source="synthetic-weekdays-test-only",
                    coverage_start=days[0],
                    coverage_end=days[-1],
                    sessions=days,
                ),
            )
            rows = []
            for index, day in enumerate([day for day in days if day <= date(2026, 10, 23)][-100:]):
                value = str(1 + index / 1000)
                for adjustment in ("raw", "qfq"):
                    rows.append(
                        {
                            "trade_date": day,
                            "adjustment": adjustment,
                            "open": value,
                            "close": value,
                            "high": value,
                            "low": value,
                            "volume": "100",
                        }
                    )
            with monkeypatch.context() as clock:
                clock.setattr("app.services.market.now_iso", lambda: "2026-10-23T16:00:00+08:00")
                await create_services(session, get_settings()).market.replace_bars(
                    "515880",
                    MarketImport(source="synthetic-workflow-test-only", bars=rows),
                    now=datetime(2026, 10, 23, 16, tzinfo=SHANGHAI),
                )
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
def service_project(tmp_path, monkeypatch):
    with isolated_service_project(tmp_path, monkeypatch) as project:
        yield project
