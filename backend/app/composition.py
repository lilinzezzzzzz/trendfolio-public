"""为同一 CLI 会话显式组装 Service；复用各业务模块的工厂。"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dao.context import ContextDao
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research import ResearchDao
from app.dao.research_targets import ResearchTargetDao
from app.infrastructure import processes
from app.infrastructure.research_archive import ResearchArchive
from app.providers.market import MarketDataProvider
from app.resources import create_archive
from app.services.market import MarketService, new_market_service
from app.services.materials import MaterialService, new_material_service
from app.services.portfolio import PortfolioService, new_portfolio_service
from app.services.reports import ReportService, new_report_service
from app.services.research_targets import ResearchTargetService, new_research_target_service
from app.services.trend import TrendService, new_trend_service
from app.services.workflow import WorkflowService, new_workflow_service
from app.services.workflow_data import WorkflowDataService, new_workflow_data_service


@dataclass(frozen=True)
class Services:
    portfolio: PortfolioService
    market: MarketService
    trend: TrendService
    reports: ReportService
    workflow: WorkflowService
    workflow_data: WorkflowDataService
    targets: ResearchTargetService
    materials: MaterialService


def create_services(
    session: AsyncSession,
    settings: Settings,
    *,
    market_provider: MarketDataProvider | None = None,
    archive: ResearchArchive | None = None,
) -> Services:
    portfolio_dao = PortfolioDao(session)
    market_dao = MarketDao(session)
    research_dao = ResearchDao(session)
    target_dao = ResearchTargetDao(session)
    context_dao = ContextDao(session)
    targets = new_research_target_service(target_dao)
    provider = (
        market_provider
        if market_provider is not None
        else MarketDataProvider(settings=settings.research.data, runner=processes.run_provider)
    )
    archive = archive if archive is not None else create_archive(settings)
    portfolio = new_portfolio_service(
        dao=portfolio_dao, market_dao=market_dao, target_dao=target_dao
    )
    market = new_market_service(
        dao=market_dao,
        targets=targets,
        provider=provider,
        settings=settings,
    )
    trend = new_trend_service(dao=market_dao, market=market, settings=settings)
    materials = new_material_service(
        dao=market_dao, market=market, targets=targets, archive=archive, settings=settings
    )
    reports = new_report_service(
        dao=research_dao, portfolio=portfolio, trend=trend, targets=targets
    )
    workflow = new_workflow_service(
        dao=research_dao,
        market=market,
        trend=trend,
        archive=archive,
        settings=settings,
        targets=targets,
        materials=materials,
        context_dao=context_dao,
    )
    workflow_data = new_workflow_data_service(
        dao=market_dao,
        targets=targets,
        market=market,
        provider=provider,
        settings=settings,
        materials=materials,
        archive=archive,
    )
    return Services(
        portfolio=portfolio,
        market=market,
        trend=trend,
        reports=reports,
        workflow=workflow,
        workflow_data=workflow_data,
        targets=targets,
        materials=materials,
    )
