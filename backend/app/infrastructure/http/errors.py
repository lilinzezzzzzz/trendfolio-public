"""标准错误响应与异常到 HTTP 的映射；不定义业务异常类型。"""

import sqlite3

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException

from app.errors import (
    AppError,
    DependencyTimeout,
    DependencyUnavailable,
    DomainError,
    ForecastValidationError,
    InvalidInput,
    InvalidQuery,
    ReportNotFoundError,
    ResourceNotFound,
    StateConflict,
)
from app.schemas.common import ErrorDetail, ErrorResponse


def status_for_error(error: AppError) -> int:
    """普通响应和 JSONL 终止事件共用同一映射。"""
    match error:
        case InvalidQuery():
            return 400
        case ResourceNotFound():
            return 404
        case StateConflict():
            return 409
        case InvalidInput():
            return 422
        case DependencyUnavailable():
            return 503
        case DependencyTimeout():
            return 504
        case _:
            return 500


def error_response(
    request: Request,
    code: str,
    message: str,
    status_code: int,
    details: list[ErrorDetail] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "unavailable")
    body = ErrorResponse(code=code, message=message, details=details or [], request_id=request_id)
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(),
        headers={"X-Request-ID": request_id, "Cache-Control": "no-store"},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ReportNotFoundError)
    async def report_not_found(request: Request, exc: ReportNotFoundError) -> JSONResponse:
        return error_response(request, "NOT_FOUND", str(exc), 404)

    @app.exception_handler(ForecastValidationError)
    async def forecast_error(request: Request, exc: ForecastValidationError) -> JSONResponse:
        return error_response(request, exc.code, str(exc), 422)

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
        return error_response(request, "DOMAIN_ERROR", str(exc), 409)

    @app.exception_handler(AppError)
    async def application_error(request: Request, exc: AppError) -> JSONResponse:
        return error_response(request, exc.code, exc.message, status_for_error(exc))

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        return error_response(request, code, str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # 仅返回字段错误说明，避免泄露被拒绝的请求体或异常上下文。
        details = [
            ErrorDetail(field=".".join(str(part) for part in item["loc"]), message=item["msg"])
            for item in exc.errors()
        ]
        return error_response(request, "VALIDATION_ERROR", "请求参数无效", 422, details)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
        return error_response(request, "DATA_CONFLICT", "数据冲突；请刷新后核对", 409)

    @app.exception_handler(OperationalError)
    async def database_error(request: Request, exc: OperationalError) -> JSONResponse:
        sqlite_code = getattr(exc.orig, "sqlite_errorcode", 0)
        if sqlite_code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            return error_response(request, "DATABASE_BUSY", "数据库正忙，请稍后重试", 503)
        return await unexpected_error(request, exc)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return error_response(request, "INTERNAL_ERROR", "服务暂时不可用，请稍后重试", 500)
