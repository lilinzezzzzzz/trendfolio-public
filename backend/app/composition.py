"""CLI 和任务会话的依赖装配，以及 HTTP 共用的配置工厂。"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dao.context import ContextDao
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research import ResearchDao
from app.dao.research_targets import ResearchTargetDao
from app.dao.strategy import StrategyDao
from app.infrastructure import processes
from app.infrastructure.files import FileStorage
from app.infrastructure.research_archive import ResearchArchive
from app.providers.calendar import verified_calendar
from app.providers.hithink import HithinkProvider
from app.providers.market import MarketDataProvider
from app.services.account_updates import AccountUpdates
from app.services.hithink import HithinkService
from app.services.market import MarketService
from app.services.materials import MaterialService
from app.services.portfolio import PortfolioService
from app.services.reports import ReportService
from app.services.research_supplement import ResearchSupplement
from app.services.research_targets import ResearchTargetService
from app.services.strategy import StrategyService
from app.services.trend import TrendService
from app.services.workflow import WorkflowService
from app.services.workflow_data import WorkflowDataService


def create_archive(settings: Settings) -> ResearchArchive:
    research = settings.research
    storage = FileStorage(directory=research.storage_path(), settings=research.storage)
    return ResearchArchive(storage=storage)


def create_hithink_service(settings: Settings) -> HithinkService:
    provider = HithinkProvider(settings.research.data.sources.hithink)
    return HithinkService(provider, create_market_provider(settings))


def create_market_provider(settings: Settings) -> MarketDataProvider:
    return MarketDataProvider(settings=settings.research.data, runner=processes.run_provider)


def build_material_service(
    dao: MarketDao,
    market: MarketService,
    targets: ResearchTargetService,
    archive: ResearchArchive,
    settings: Settings,
) -> MaterialService:
    return MaterialService(
        dao,
        market,
        targets,
        archive,
        settings.research.data,
        settings.research.strategy.parameters(),
    )


def build_workflow_data_service(
    dao: MarketDao,
    targets: ResearchTargetService,
    market: MarketService,
    provider: MarketDataProvider,
    settings: Settings,
    materials: MaterialService,
    archive: ResearchArchive,
) -> WorkflowDataService:
    return WorkflowDataService(
        dao=dao,
        targets=targets,
        market=market,
        provider=provider,
        calendar_provider=verified_calendar,
        settings=settings.research,
        materials=materials,
        archive=archive,
        supplement=ResearchSupplement(
            HithinkService(HithinkProvider(settings.research.data.sources.hithink), provider),
            archive,
        ),
        prepare_timeout=settings.material_prepare_timeout_seconds,
    )


@dataclass(frozen=True)
class ResearchServices:
    market: MarketService
    trend: TrendService
    strategy: StrategyService
    workflow: WorkflowService
    workflow_data: WorkflowDataService
    targets: ResearchTargetService
    materials: MaterialService


def create_research_services(
    session: AsyncSession,
    settings: Settings,
    *,
    market_provider: MarketDataProvider | None = None,
    archive: ResearchArchive | None = None,
) -> ResearchServices:
    market_dao = MarketDao(session)
    research_dao = ResearchDao(session)
    target_dao = ResearchTargetDao(session)
    context_dao = ContextDao(session)
    targets = ResearchTargetService(target_dao)
    provider = market_provider if market_provider is not None else create_market_provider(settings)
    archive = archive if archive is not None else create_archive(settings)
    market = MarketService(
        dao=market_dao,
        targets=targets,
        provider=provider,
        settings=settings.research.data,
    )
    trend = TrendService(market_dao, market, settings.research.strategy.parameters())
    materials = build_material_service(
        dao=market_dao, market=market, targets=targets, archive=archive, settings=settings
    )
    strategy = StrategyService(StrategyDao(session))
    workflow_data = build_workflow_data_service(
        dao=market_dao,
        targets=targets,
        market=market,
        provider=provider,
        settings=settings,
        materials=materials,
        archive=archive,
    )
    workflow = WorkflowService(
        data=workflow_data,
        dao=research_dao,
        market=market,
        trend=trend,
        archive=archive,
        settings=settings,
        targets=targets,
        materials=materials,
        context_dao=context_dao,
        strategy=strategy,
    )
    return ResearchServices(
        market=market,
        trend=trend,
        workflow=workflow,
        strategy=strategy,
        workflow_data=workflow_data,
        targets=targets,
        materials=materials,
    )


@dataclass(frozen=True)
class Services(ResearchServices):
    account_updates: AccountUpdates
    portfolio: PortfolioService
    reports: ReportService


def create_services(
    session: AsyncSession,
    settings: Settings,
    *,
    market_provider: MarketDataProvider | None = None,
    archive: ResearchArchive | None = None,
) -> Services:
    research = create_research_services(
        session,
        settings,
        market_provider=market_provider,
        archive=archive,
    )
    portfolio = PortfolioService(
        dao=PortfolioDao(session),
        market_dao=MarketDao(session),
        target_dao=ResearchTargetDao(session),
    )
    reports = ReportService(
        dao=ResearchDao(session),
        portfolio=portfolio,
        trend=research.trend,
        targets=research.targets,
    )
    return Services(
        account_updates=AccountUpdates(portfolio, research.workflow),
        portfolio=portfolio,
        reports=reports,
        market=research.market,
        trend=research.trend,
        workflow=research.workflow,
        strategy=research.strategy,
        workflow_data=research.workflow_data,
        targets=research.targets,
        materials=research.materials,
    )
