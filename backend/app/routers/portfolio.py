from fastapi import APIRouter

from app.services.portfolio import PortfolioServiceDep
from app.services.workflow import WorkflowServiceDep

from ..schemas import BaselineInput, EntryInput, PreferencesInput
from ..schemas.responses import EntryResult, LedgerOutput, PortfolioOutput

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
    await portfolio_service.initialize(payload)
    return await portfolio_service.overview()


@router.get("/ledger", response_model=list[LedgerOutput])
async def get_ledger(portfolio_service: PortfolioServiceDep):
    return await portfolio_service.ledger()


@router.post("/ledger", response_model=EntryResult)
async def create_entry(
    payload: EntryInput,
    portfolio_service: PortfolioServiceDep,
    workflow_service: WorkflowServiceDep,
):
    row, created = await portfolio_service.add_entry(payload)
    entry = portfolio_service.entry_dict(row)
    warning = await workflow_service.refresh_after_write()
    return {
        "created": created,
        "entry": entry,
        "context_warning": warning,
    }


@router.get("/preferences", response_model=PreferencesInput)
async def preferences(portfolio_service: PortfolioServiceDep):
    return await portfolio_service.preferences()


@router.put("/preferences", response_model=PreferencesInput)
async def save_preferences(
    payload: PreferencesInput,
    portfolio_service: PortfolioServiceDep,
    workflow_service: WorkflowServiceDep,
):
    result = await portfolio_service.save_preferences(payload)
    await workflow_service.refresh_after_write()
    return result
