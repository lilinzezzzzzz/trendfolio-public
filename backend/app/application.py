"""显式装配 HTTP 应用；lifespan 独占运行资源的创建与清理。"""

from collections.abc import AsyncGenerator
from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI
from loguru import logger

from app.api import router
from app.config import PROJECT_ROOT, Settings
from app.infrastructure.agents.codex import CodexHarness
from app.infrastructure.database import check_database_revision, create_database_engine
from app.infrastructure.files import FileStorage
from app.infrastructure.http import errors
from app.infrastructure.http.frontend import FrontendFiles, check_frontend_directory
from app.infrastructure.http.middleware import RequestMiddleware
from app.infrastructure.http.sessions import session_factory_scope
from app.infrastructure.logging import configure_logging
from app.services.agent import AgentService
from app.services.agent_tasks import AgentTaskService
from app.services.chat import ChatService
from app.utils.database_lock import operation_lock


def new_agent_service(settings: Settings) -> AgentService:
    return AgentService(
        storage=FileStorage(settings.database_path.parent, settings.research.storage),
        project_directory=PROJECT_ROOT,
        harness=CodexHarness(settings.agent_task_codex_version),
    )


def create_app(settings: Settings) -> FastAPI:
    application = FastAPI(
        title=settings.application.title,
        version=settings.application.version,
        docs_url=settings.application.docs_path if settings.application.docs_enabled else None,
        redoc_url=settings.application.redoc_path if settings.application.redoc_enabled else None,
        openapi_url=settings.application.openapi_path
        if settings.application.openapi_enabled
        else None,
        lifespan=lifespan,
    )
    application.state.settings = settings
    application.state.agent_service = new_agent_service(settings)
    application.add_middleware(RequestMiddleware, settings=settings)
    errors.register_error_handlers(application)
    _register_api_routes(application)
    _mount_frontend(application, settings)
    return application


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncGenerator[None]:
    settings: Settings = application.state.settings
    try:
        configure_logging(settings.logging)
        if settings.serve_frontend:
            check_frontend_directory(settings.frontend_dir)
        with ExitStack() as runtime:
            engine = create_database_engine(settings)
            try:
                runtime.enter_context(operation_lock(settings.database_path))
                await check_database_revision(engine, settings)
                with session_factory_scope(application, engine):
                    chat = ChatService(settings.database_path.parent / "codex")
                    application.state.chat_service = chat
                    tasks = AgentTaskService(
                        application.state.session_factory,
                        application.state.agent_service,
                        submissions_enabled=settings.agent_tasks_enabled,
                    )
                    application.state.agent_task_service = tasks
                    try:
                        await tasks.start()
                        yield
                    finally:
                        try:
                            await tasks.close()
                        finally:
                            await chat.close()
            finally:
                # 引擎释放完成后再退出 runtime，解除数据库操作锁。
                await engine.dispose()
    finally:
        await logger.complete()


def _register_api_routes(application: FastAPI) -> None:
    # 保留既有聚合路由及错误 Schema，确保 API 在 SPA 前注册。
    application.include_router(router)


def _mount_frontend(application: FastAPI, settings: Settings) -> None:
    if not settings.serve_frontend:
        return
    application.mount(
        "/",
        FrontendFiles(
            directory=settings.frontend_dir,
            reserved_paths=[
                settings.application.docs_path,
                settings.application.redoc_path,
                settings.application.openapi_path,
            ],
        ),
        name="frontend",
    )
