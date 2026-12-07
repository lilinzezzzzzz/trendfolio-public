"""Prepare, submit, and archive a user's single-ETF Codex forecast."""

from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import UUID

from anyio import to_thread
from fastapi import Depends
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.composition import create_services
from app.config import SHANGHAI
from app.domain.target_research import ETF_SESSION_CLOSE
from app.errors import AppError, DomainError
from app.infrastructure.research_archive import NoteExportConflict
from app.resources import ArchiveDep, ResearchDaoDep, SettingsDep
from app.schemas.agent_task import AgentTaskSnapshot, AgentTaskSubmission
from app.schemas.target_research import (
    StoredTargetResearch,
    TargetResearchArchiveReceipt,
    TargetResearchEvidence,
    TargetResearchResult,
    TargetResearchSubmission,
)
from app.schemas.workflow import NoteInput
from app.services.agent_tasks import AgentResearchWork, AgentTaskServiceDep
from app.services.workflow import WorkflowService, WorkflowServiceDep


def _stale() -> AppError:
    return AppError("TARGET_RESEARCH_STALE", "研究范围、策略或行情已变化，请重新准备材料。", 409)


def _evidence(workflow: WorkflowService, symbol: str, version: str) -> TargetResearchEvidence:
    frozen = workflow.portable_context(version)
    context = frozen["context"]
    if (
        context.get("purpose") != "codex-target-forecast"
        or context["selected_symbols"] != [symbol]
        or context["context_version"] != version
    ):
        raise AppError("NOT_FOUND", "找不到该标的的冻结研究材料。", 404)
    market = frozen["market_evidence"]
    calendar = market["calendar"] or {}
    bars = market["daily_evidence"][symbol]["qfq"]
    return TargetResearchEvidence(
        symbol=symbol,
        context_version=context["context_version"],
        evidence_version=Path(context["market_evidence_file"]).stem,
        prepared_at=context["generated_at"],
        evidence_cutoff=(
            f"{bars[-1]['trade_date']}T{ETF_SESSION_CLOSE.isoformat()}+08:00" if bars else None
        ),
        framework_version=context["framework_version"],
        framework_revision=context["framework_revision"],
        strategy_revision=context["strategy"]["revision"],
        calculation_revision=context["daily_calculation"]["revision"],
        calendar_source=calendar.get("source"),
        calendar_coverage_start=calendar.get("coverage_start"),
        calendar_coverage_end=calendar.get("coverage_end"),
        forecast_sessions=context["forecast_sessions"],
        qfq=bars,
        indicator_contract=context["indicator_contract"],
        metrics=context["metrics"],
        key_levels=context["key_levels"],
        gaps=context["data_gaps"],
    )


def _note_request_id(task_id: UUID) -> str:
    return f"codex-etf-{task_id}"


def _archive_note(
    task_id: UUID, result: StoredTargetResearch, evidence: TargetResearchEvidence
) -> NoteInput:
    gaps = " ".join(gap.reason for gap in evidence.gaps)
    return NoteInput(
        request_id=_note_request_id(task_id),
        author="agent",
        context_version=evidence.context_version,
        body=(
            f"ETF {evidence.symbol} 网页趋势预测\n"
            f"框架 {evidence.framework_version} · 修订 {evidence.framework_revision}\n"
            f"默认日线策略修订 {evidence.strategy_revision} · "
            f"参数版本 {evidence.calculation_revision}\n"
            f"行情截止 {evidence.evidence_cutoff} · 前复权 · 冻结证据 {evidence.evidence_version}\n"
            f"冻结上下文 {evidence.context_version}\n"
            f"Codex 任务 {task_id}\n"
            f"资料缺口 {gaps}\n\n"
            f"{result.forecast.model_dump_json()}"
        ),
    )


class TargetResearchService:
    def __init__(
        self,
        settings: SettingsDep,
        workflow: WorkflowServiceDep,
        tasks: AgentTaskServiceDep,
        dao: ResearchDaoDep,
        archive: ArchiveDep,
    ) -> None:
        self._settings = settings
        self._workflow = workflow
        self._tasks = tasks
        self._dao = dao
        self._archive = archive

    async def prepare(self, symbol: str) -> TargetResearchEvidence:
        context = await self._workflow.prepare_target_research(symbol)
        return _evidence(self._workflow, symbol, context["context_version"])

    async def submit(
        self, symbol: str, payload: TargetResearchSubmission
    ) -> tuple[AgentTaskSnapshot, bool]:
        settings = self._settings
        version = payload.context_version

        async def load_evidence(db: AsyncSession) -> TargetResearchEvidence:
            if not settings.target_research_submission_enabled:
                raise AppError("TARGET_RESEARCH_DISABLED", "Codex 标的研究已暂停。", 409)
            workflow = create_services(db, settings).workflow
            basis = await workflow.target_research_basis(symbol, datetime.now(SHANGHAI))
            if basis.version != version:
                raise _stale()
            try:
                evidence = _evidence(workflow, symbol, version)
            except AppError, DomainError, OSError:
                raise _stale() from None
            if any(gap.blocking for gap in evidence.gaps):
                raise AppError("TARGET_RESEARCH_BLOCKED", "请先核对冻结材料中的阻塞缺口。", 409)
            return evidence

        return await self._tasks.submit(
            AgentTaskSubmission(
                task_scope_id=payload.task_scope_id,
                client_request_id=payload.client_request_id,
                message=symbol,
            ),
            research=AgentResearchWork(context_version=version, load_evidence=load_evidence),
        )

    async def _result(
        self, symbol: str, task_id: UUID
    ) -> tuple[StoredTargetResearch, TargetResearchEvidence]:
        result = await self._tasks.research_result(task_id)
        if result.forecast.symbol != symbol:
            raise AppError("NOT_FOUND", "找不到该标的的研究结果。", 404)
        evidence = _evidence(self._workflow, symbol, result.context_version)
        if result.evidence_version != evidence.evidence_version:
            raise DomainError("研究结果与冻结证据版本不符")
        return result, evidence

    async def result(self, symbol: str, task_id: UUID) -> TargetResearchResult:
        result, evidence = await self._result(symbol, task_id)
        expected = _archive_note(task_id, result, evidence).model_dump(mode="json")
        note = await self._dao.by_request(expected["request_id"])
        note_id = None
        export_pending = False
        if (
            note is not None
            and note.payload.get("kind") == "agent_note"
            and all(note.payload.get(key) == value for key, value in expected.items())
        ):
            export_pending = not await to_thread.run_sync(
                self._archive.note_export_matches, note.as_dict()
            )
            if not export_pending:
                note_id = UUID(note.id)
        return TargetResearchResult(
            evidence=evidence,
            forecast=result.forecast,
            archived_note_id=note_id,
            note_export_pending=export_pending,
        )

    async def archive(
        self, symbol: str, task_id: UUID, *, repair_export: bool = False
    ) -> TargetResearchArchiveReceipt:
        result, evidence = await self._result(symbol, task_id)
        note, created = await self._workflow.archive_completed_forecast(
            _archive_note(task_id, result, evidence)
        )
        try:
            await to_thread.run_sync(
                lambda: self._archive.export_note(note.as_dict(), repair=repair_export)
            )
        except NoteExportConflict as exc:
            raise AppError("TARGET_RESEARCH_NOTE_EXPORT_CONFLICT", str(exc), 409) from exc
        except OSError as exc:
            raise AppError(
                "TARGET_RESEARCH_NOTE_EXPORT_FAILED",
                "研究笔记已写入数据库，本地文件导出失败，请重试留档。",
                503,
            ) from exc
        # 无法立即获得索引锁时，由下一次上下文准备按数据库修订重新发布。
        if await self._workflow.refresh_after_write(
            export_missing_notes=False, wait_for_lock=False
        ):
            logger.warning("研究笔记 {} 已留档，滚动上下文尚未刷新", note.id)
        return TargetResearchArchiveReceipt(
            note_id=UUID(note.id),
            created=created,
            context_version=evidence.context_version,
            evidence_version=evidence.evidence_version,
        )


def new_target_research_service(
    settings: SettingsDep,
    workflow: WorkflowServiceDep,
    tasks: AgentTaskServiceDep,
    dao: ResearchDaoDep,
    archive: ArchiveDep,
) -> TargetResearchService:
    return TargetResearchService(settings, workflow, tasks, dao, archive)


TargetResearchServiceDep = Annotated[TargetResearchService, Depends(new_target_research_service)]
