"""用合成账户验证构造注入、HTTP 依赖替换与 CLI 业务装配。"""

import argparse
import json
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, create_autospec

from app import workflow_cli
from app.config import SHANGHAI
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research_targets import ResearchTargetDao
from app.models import LedgerEntry
from app.providers.market import MarketDataProvider
from app.resources import get_market_provider
from app.schemas import BaselineInput, MarketImport
from app.services.portfolio import PortfolioService
from entrypoints import cli


async def test_portfolio_business_accepts_injected_daos_without_database(baseline):
    dao = create_autospec(PortfolioDao, instance=True)
    market_dao = create_autospec(MarketDao, instance=True)
    dao.get_baseline.return_value = BaselineInput.model_validate(baseline)
    dao.latest_holdings_snapshot.return_value = None
    dao.entries.return_value = [
        LedgerEntry(kind="deposit", amount_fen=10000),
        LedgerEntry(kind="buy", symbol="515880", quantity=10, unit_price="0.5", fees_fen=2),
    ]
    market_dao.latest_quote.return_value = None
    service = PortfolioService(
        dao=dao, market_dao=market_dao, target_dao=create_autospec(ResearchTargetDao, instance=True)
    )

    account = await service.overview()

    assert account["cash_fen"] == 10498
    assert account["positions"][0]["quantity"] == 1010
    assert account["positions"][0]["total_cost_fen"] == 60502
    assert account["net_contributions_since_baseline_fen"] == 10000
    assert account["estimated_investment_change_since_baseline_fen"] == -2


def test_http_can_replace_market_provider_without_replacing_business(ready):
    provider = create_autospec(MarketDataProvider, instance=True)
    day = (datetime.now(SHANGHAI) - timedelta(days=1)).date()
    provider.daily.return_value = MarketImport.model_validate(
        {
            "source": "synthetic-injected-provider-only",
            "bars": [
                {
                    "trade_date": day,
                    "adjustment": adjustment,
                    "open": "1",
                    "high": "1",
                    "low": "1",
                    "close": "1",
                    "volume": "10",
                }
                for adjustment in ("raw", "qfq")
            ],
        }
    )
    ready.app.dependency_overrides[get_market_provider] = lambda: provider
    try:
        response = ready.post("/api/v1/market/515880/sync")
        assert response.status_code == 200
        assert response.json()["sessions"] == 1
        assert response.json()["source"] == "synthetic-injected-provider-only"
        assert ready.get("/api/v1/sync-runs").json()[0]["status"] == "success"
        provider.daily.assert_awaited_once()
        assert provider.daily.await_args.args[0] == "515880"
    finally:
        ready.app.dependency_overrides.clear()


async def test_cli_report_context_note_and_offline_analysis(study, settings, capsys, monkeypatch):
    # 外部访问设为失败，确保 offline 命令仅使用合成测试库。
    fetch = AsyncMock(side_effect=AssertionError("offline CLI must not collect"))
    monkeypatch.setattr(MarketDataProvider, "daily", fetch)
    monkeypatch.setattr(MarketDataProvider, "snapshot", fetch)

    code = await cli.run_data_command(argparse.Namespace(command="report", output=None), settings)
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["portfolio"]["initialized"]
    assert len(report["trends"]) == 1

    assert await workflow_cli.run_command(argparse.Namespace(command="context"), settings) == 0
    context = json.loads(capsys.readouterr().out)
    assert context["path"] == str(settings.research.storage_path() / "current_context.json")

    note_file = settings.data_dir.parent / "synthetic-note.json"
    note_file.write_text(
        json.dumps({"request_id": "synthetic-cli-note", "body": "合成 CLI 研究笔记"})
    )
    assert (
        await workflow_cli.run_command(argparse.Namespace(command="note", file=note_file), settings)
        == 0
    )
    note = json.loads(capsys.readouterr().out)
    assert note["created"] and note["note"]["body"] == "合成 CLI 研究笔记"

    code = await workflow_cli.run_command(
        argparse.Namespace(
            command="analyze",
            slot="close",
            offline=True,
            request_id="synthetic-cli-analysis",
        ),
        settings,
    )
    analysis = json.loads(capsys.readouterr().out)
    assert analysis["id"]
    assert code == (0 if analysis["status"] in {"ready", "skipped"} else 2)
    fetch.assert_not_awaited()
