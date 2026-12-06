from fastapi import APIRouter

from .routers import agent, chat, health, market, portfolio, research, research_targets, strategies
from .schemas.common import ErrorResponse

router = APIRouter(
    prefix="/api",
    responses={code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 422, 500, 503)},
)
router.include_router(health.router)
for business in (
    agent.router,
    chat.router,
    portfolio.router,
    market.router,
    research.router,
    research_targets.router,
    strategies.router,
):
    router.include_router(business, prefix="/v1")
