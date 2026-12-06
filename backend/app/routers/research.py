import asyncio
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Path

from app.resources import SettingsDep
from app.services.materials import MaterialServiceDep
from app.services.reports import ReportServiceDep
from app.services.workflow import WorkflowServiceDep
from app.services.workflow_data import WorkflowDataServiceDep

from ..errors import AppError
from ..schemas.materials import MaterialInventory, PrepareMaterialInput
from ..schemas.research import TrendAnalysis
from ..schemas.responses import ReportSummary
from ..schemas.workflow import AnalysisInput, ContextSelection, NoteInput

router = APIRouter(tags=["research"])


@router.get("/trends", response_model=list[TrendAnalysis])
async def get_trends(report_service: ReportServiceDep):
    return await report_service.trends()


@router.get("/export")
async def export_context(report_service: ReportServiceDep) -> dict[str, Any]:
    return await report_service.export_context()


@router.post("/reports", status_code=201)
async def snapshot_report(report_service: ReportServiceDep) -> dict[str, Any]:
    return await report_service.snapshot_report()


@router.get("/reports", response_model=list[ReportSummary])
async def reports(report_service: ReportServiceDep):
    return await report_service.reports()


@router.get("/reports/{report_id}")
async def report(report_id: UUID, report_service: ReportServiceDep) -> dict[str, Any]:
    return await report_service.report(report_id)


@router.get("/workflow/context")
async def workflow_context(workflow_service: WorkflowServiceDep) -> dict[str, Any]:
    return await workflow_service.prepare_context()


@router.get("/workflow/context/versions/{version}")
async def context_version(
    version: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
    workflow: WorkflowServiceDep,
) -> dict[str, Any]:
    return workflow.context_bundle(version)


@router.get("/workflow/materials", response_model=MaterialInventory)
async def research_materials(materials: MaterialServiceDep):
    return await materials.inventory()


@router.get("/workflow/context/versions/{version}/export")
async def export_context_version(
    version: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
    workflow: WorkflowServiceDep,
) -> dict[str, Any]:
    return workflow.portable_context(version)


@router.post("/workflow/context/prepare")
async def prepare_research_context(
    workflow: WorkflowServiceDep,
    payload: ContextSelection | None = None,
) -> dict[str, Any]:
    context = await workflow.prepare_context(**(payload.model_dump() if payload else {}))
    return {"context": context}


@router.post("/workflow/materials/prepare")
async def prepare_research_material(
    payload: PrepareMaterialInput,
    data: WorkflowDataServiceDep,
    materials: MaterialServiceDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    try:
        # 网页按标的一次补取，CLI 批量任务仍使用配置中的完整重试策略。
        async with asyncio.timeout(settings.material_prepare_timeout_seconds):
            collection = await data.sync(symbols=[payload.symbol], single_attempt=True)
            inventory = await materials.fresh_inventory()
            return {"collection": collection, "inventory": inventory}
    except TimeoutError as exc:
        raise AppError(
            "COLLECTION_TIMEOUT", "本次补取超时；已有资料保留，请重新检查缺口后重试", 503
        ) from exc


@router.get("/workflow/reports")
async def workflow_reports(workflow_service: WorkflowServiceDep) -> list[dict[str, Any]]:
    return await workflow_service.reports()


@router.get("/workflow/reports/{report_id}")
async def workflow_report(report_id: UUID, workflow_service: WorkflowServiceDep) -> dict[str, Any]:
    return await workflow_service.report(report_id)


@router.post("/workflow/reports", status_code=201)
async def create_workflow_report(
    payload: AnalysisInput, workflow_service: WorkflowServiceDep
) -> dict[str, Any]:
    return await workflow_service.analyze_session(payload)


@router.post("/workflow/notes", status_code=201)
async def create_workflow_note(
    payload: NoteInput, workflow_service: WorkflowServiceDep
) -> dict[str, Any]:
    return await workflow_service.add_note(payload)
