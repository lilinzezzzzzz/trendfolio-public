from fastapi import APIRouter

from app.dependencies import AccountUpdatesDep, PortfolioServiceDep

from ..schemas.portfolio import (
    BaselineInput,
    EntryInput,
    EntryResult,
    LedgerOutput,
    PortfolioOutput,
    PreferencesInput,
)

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio", response_model=PortfolioOutput, response_model_exclude_unset=True)
async def get_portfolio(portfolio_service: PortfolioServiceDep):
    return await portfolio_service.overview()


@router.post(
    "/portfolio/initialize",
    status_code=201,
    response_model=PortfolioOutput,
    response_model_exclude_unset=True,
)
async def initialize(payload: BaselineInput, portfolio_service: PortfolioServiceDep):
    return await portfolio_service.initialize_and_overview(payload)


@router.get("/ledger", response_model=list[LedgerOutput])
async def get_ledger(portfolio_service: PortfolioServiceDep):
    return await portfolio_service.ledger()


@router.post("/ledger", response_model=EntryResult)
async def create_entry(
    payload: EntryInput,
    updates: AccountUpdatesDep,
) -> EntryResult:
    return await updates.record(payload)


@router.get("/preferences", response_model=PreferencesInput)
async def preferences(portfolio_service: PortfolioServiceDep):
    return await portfolio_service.preferences()


@router.put("/preferences", response_model=PreferencesInput)
async def save_preferences(
    payload: PreferencesInput,
    updates: AccountUpdatesDep,
):
    return await updates.save_preferences(payload)
