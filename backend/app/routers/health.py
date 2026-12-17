from fastapi import APIRouter, Depends

from app.dependencies import require_database

from ..schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    dependencies=[Depends(require_database)],
    response_model=HealthResponse,
    summary="获取健康状态",
    response_description="成功响应",
)
async def get_health() -> HealthResponse:
    return HealthResponse(status="ok", database="ok")
