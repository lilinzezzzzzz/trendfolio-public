from fastapi import APIRouter
from sqlalchemy import text

from app.infra.database import SessionDep

from ..config import settings
from ..schemas.common import HealthResponse
from ..schemas.responses import LegacyHealth

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="获取健康状态",
    response_description="成功响应",
)
async def get_health(session: SessionDep):
    await session.execute(text("SELECT 1"))
    return HealthResponse(status="ok", database="ok")


@router.get(
    "/v1/health",
    response_model=LegacyHealth,
    summary="兼容旧版健康检查",
    response_description="成功响应",
)
async def legacy_health(session: SessionDep):
    await session.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "version": settings.application.version,
        "mode": "local-research-no-execution",
    }
