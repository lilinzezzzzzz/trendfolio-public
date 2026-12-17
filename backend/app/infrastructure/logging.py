import logging as std_logging
import sys

from loguru import logger

from app.config import LoggingSettings


class InterceptHandler(std_logging.Handler):
    """将 Uvicorn 的标准日志转发到统一的 Loguru 输出端。"""

    def emit(self, record: std_logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        logger.opt(exception=record.exc_info).log(level, record.getMessage())


def configure_logging(settings: LoggingSettings) -> None:
    settings.directory.mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.configure(extra={"request_id": "-"})
    options = {
        "level": settings.level,
        "format": settings.format,
        "backtrace": False,
        "diagnose": False,
        "enqueue": False,
        "colorize": False,
        "serialize": settings.serialize,
        "catch": True,
    }
    logger.add(
        settings.directory / settings.filename,
        rotation=settings.rotation,
        retention=settings.retention,
        compression=None if settings.compression == "none" else settings.compression,
        encoding="utf-8",
        **options,
    )
    if settings.console:
        logger.add(sys.stderr, **options)
    for name in ("uvicorn", "uvicorn.error"):
        standard_logger = std_logging.getLogger(name)
        standard_logger.handlers = [InterceptHandler()]
        standard_logger.setLevel(std_logging.DEBUG)
        standard_logger.propagate = False
    # 请求日志由中间件统一记录；lifespan 不重新启用 CLI 关闭的 access logger。
    access_logger = std_logging.getLogger("uvicorn.access")
    access_logger.handlers = []
    access_logger.propagate = False
