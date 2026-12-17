"""请求作用域的配置、DAO 与基础设施依赖，不装配业务用例。"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import create_archive, create_market_provider
from app.config import Settings
from app.dao.context import ContextDao
from app.dao.market import MarketDao
from app.dao.portfolio import PortfolioDao
from app.dao.research import ResearchDao
from app.dao.research_targets import ResearchTargetDao
from app.domain.strategy import StrategyParameters
from app.infrastructure.http.sessions import get_session
from app.infrastructure.research_archive import ResearchArchive
from app.providers.market import MarketDataProvider


async def get_settings(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def current_strategy(request: Request) -> Callable[[], StrategyParameters]:
    # 预测可能跨越配置发布，返回时必须读取最新快照。
    return lambda: request.app.state.settings.research.strategy.parameters()


CurrentStrategyDep = Annotated[Callable[[], StrategyParameters], Depends(current_strategy)]


async def get_archive(settings: SettingsDep) -> ResearchArchive:
    return create_archive(settings)


ArchiveDep = Annotated[ResearchArchive, Depends(get_archive)]


async def get_portfolio_dao(session: SessionDep) -> PortfolioDao:
    return PortfolioDao(session)


async def get_market_dao(session: SessionDep) -> MarketDao:
    return MarketDao(session)


async def get_research_dao(session: SessionDep) -> ResearchDao:
    return ResearchDao(session)


async def get_research_target_dao(session: SessionDep) -> ResearchTargetDao:
    return ResearchTargetDao(session)


async def get_context_dao(session: SessionDep) -> ContextDao:
    return ContextDao(session)


PortfolioDaoDep = Annotated[PortfolioDao, Depends(get_portfolio_dao)]


MarketDaoDep = Annotated[MarketDao, Depends(get_market_dao)]


ResearchDaoDep = Annotated[ResearchDao, Depends(get_research_dao)]


ResearchTargetDaoDep = Annotated[ResearchTargetDao, Depends(get_research_target_dao)]


ContextDaoDep = Annotated[ContextDao, Depends(get_context_dao)]


async def get_market_provider(settings: SettingsDep) -> MarketDataProvider:
    return create_market_provider(settings)


MarketProviderDep = Annotated[MarketDataProvider, Depends(get_market_provider)]
