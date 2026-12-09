from fastapi import APIRouter

from .routers import agent, chat, health, market, portfolio, research, research_targets, strategies
from .schemas.common import ErrorResponse

_ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "请求无效"},
    401: {"model": ErrorResponse, "description": "未通过身份校验"},
    403: {"model": ErrorResponse, "description": "禁止访问"},
    404: {"model": ErrorResponse, "description": "资源不存在"},
    409: {"model": ErrorResponse, "description": "状态冲突"},
    422: {"model": ErrorResponse, "description": "请求内容校验失败"},
    500: {"model": ErrorResponse, "description": "服务内部错误"},
    503: {"model": ErrorResponse, "description": "服务暂不可用"},
}

router = APIRouter(
    prefix="/api",
    responses=_ERROR_RESPONSES,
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
