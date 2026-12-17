"""FastAPI 依赖图。仅在 HTTP 边界声明 Depends，按请求复用协作者。"""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import (
    build_material_service,
    build_workflow_data_service,
    create_research_services,
)
from app.dao.health import check_database
from app.dao.strategy import StrategyDao
from app.resources import (
    ArchiveDep,
    ContextDaoDep,
    MarketDaoDep,
    MarketProviderDep,
    PortfolioDaoDep,
    ResearchDaoDep,
    ResearchTargetDaoDep,
    SessionDep,
    SettingsDep,
)
from app.services.account_updates import AccountUpdates
from app.services.agent import AgentService
from app.services.agent_tasks import AgentTaskService
from app.services.chat import ChatService
from app.services.intraday import IntradayService
from app.services.market import MarketService
from app.services.materials import MaterialService
from app.services.portfolio import PortfolioService
from app.services.reports import ReportService
from app.services.research_targets import ResearchTargetService
from app.services.strategy import StrategyService
from app.services.target_research import TargetResearchService
from app.services.trend import TrendService
from app.services.workflow import WorkflowService
from app.services.workflow_data import WorkflowDataService


def get_agent_service(request: Request) -> AgentService:
    return request.app.state.agent_service


AgentServiceDep = Annotated[AgentService, Depends(get_agent_service)]


def get_agent_task_service(request: Request) -> AgentTaskService:
    return request.app.state.agent_task_service


AgentTaskServiceDep = Annotated[AgentTaskService, Depends(get_agent_task_service)]


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]


def new_research_target_service(dao: ResearchTargetDaoDep) -> ResearchTargetService:
    return ResearchTargetService(dao)


ResearchTargetServiceDep = Annotated[ResearchTargetService, Depends(new_research_target_service)]


def new_strategy_service(session: SessionDep) -> StrategyService:
    return StrategyService(StrategyDao(session))


StrategyServiceDep = Annotated[StrategyService, Depends(new_strategy_service)]


def new_market_service(
    dao: MarketDaoDep,
    targets: ResearchTargetServiceDep,
    provider: MarketProviderDep,
    settings: SettingsDep,
) -> MarketService:
    return MarketService(
        dao=dao,
        targets=targets,
        provider=provider,
        settings=settings.research.data,
    )


MarketServiceDep = Annotated[MarketService, Depends(new_market_service)]


def new_trend_service(
    dao: MarketDaoDep, market: MarketServiceDep, settings: SettingsDep
) -> TrendService:
    return TrendService(dao=dao, market=market, parameters=settings.research.strategy.parameters())


TrendServiceDep = Annotated[TrendService, Depends(new_trend_service)]


def new_material_service(
    dao: MarketDaoDep,
    market: MarketServiceDep,
    targets: ResearchTargetServiceDep,
    archive: ArchiveDep,
    settings: SettingsDep,
) -> MaterialService:
    return build_material_service(
        dao=dao,
        market=market,
        targets=targets,
        archive=archive,
        settings=settings,
    )


MaterialServiceDep = Annotated[MaterialService, Depends(new_material_service)]


def new_workflow_data_service(
    dao: MarketDaoDep,
    targets: ResearchTargetServiceDep,
    market: MarketServiceDep,
    provider: MarketProviderDep,
    settings: SettingsDep,
    materials: MaterialServiceDep,
    archive: ArchiveDep,
) -> WorkflowDataService:
    return build_workflow_data_service(
        dao=dao,
        targets=targets,
        market=market,
        provider=provider,
        settings=settings,
        materials=materials,
        archive=archive,
    )


WorkflowDataServiceDep = Annotated[WorkflowDataService, Depends(new_workflow_data_service)]


def new_workflow_service(
    dao: ResearchDaoDep,
    market: MarketServiceDep,
    trend: TrendServiceDep,
    archive: ArchiveDep,
    settings: SettingsDep,
    targets: ResearchTargetServiceDep,
    materials: MaterialServiceDep,
    context_dao: ContextDaoDep,
    strategy: StrategyServiceDep,
    data: WorkflowDataServiceDep,
) -> WorkflowService:
    return WorkflowService(
        dao=dao,
        market=market,
        trend=trend,
        archive=archive,
        settings=settings,
        targets=targets,
        materials=materials,
        context_dao=context_dao,
        strategy=strategy,
        data=data,
    )


WorkflowServiceDep = Annotated[WorkflowService, Depends(new_workflow_service)]


def new_portfolio_service(
    dao: PortfolioDaoDep,
    market_dao: MarketDaoDep,
    target_dao: ResearchTargetDaoDep,
) -> PortfolioService:
    return PortfolioService(dao=dao, market_dao=market_dao, target_dao=target_dao)


PortfolioServiceDep = Annotated[PortfolioService, Depends(new_portfolio_service)]


def new_report_service(
    dao: ResearchDaoDep,
    portfolio: PortfolioServiceDep,
    trend: TrendServiceDep,
    targets: ResearchTargetServiceDep,
) -> ReportService:
    return ReportService(dao=dao, portfolio=portfolio, trend=trend, targets=targets)


ReportServiceDep = Annotated[ReportService, Depends(new_report_service)]


def new_target_research_service(
    settings: SettingsDep,
    workflow: WorkflowServiceDep,
    tasks: AgentTaskServiceDep,
    dao: ResearchDaoDep,
    archive: ArchiveDep,
) -> TargetResearchService:
    # 任务受理和发送前各自持有写事务，复核不能复用 HTTP 请求的会话。
    def workflow_factory(session: AsyncSession) -> WorkflowService:
        return create_research_services(session, settings).workflow

    return TargetResearchService(settings, workflow, tasks, dao, archive, workflow_factory)


TargetResearchServiceDep = Annotated[TargetResearchService, Depends(new_target_research_service)]


def new_account_updates(
    portfolio: PortfolioServiceDep, workflow: WorkflowServiceDep
) -> AccountUpdates:
    return AccountUpdates(portfolio, workflow)


def new_intraday_service(
    market: MarketServiceDep,
    workflow: WorkflowServiceDep,
    settings: SettingsDep,
    session: SessionDep,
) -> IntradayService:
    return IntradayService(market, workflow, settings, session)


AccountUpdatesDep = Annotated[AccountUpdates, Depends(new_account_updates)]
IntradayServiceDep = Annotated[IntradayService, Depends(new_intraday_service)]


async def require_database(session: SessionDep) -> None:
    await check_database(session)
