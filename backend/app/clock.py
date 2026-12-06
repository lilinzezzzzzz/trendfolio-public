from datetime import UTC, datetime

from app.config import SHANGHAI


def now_iso() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="microseconds")


def database_time(value: str | datetime) -> datetime:
    """数据库时间统一为 naive UTC；字符串必须显式携带时区。"""
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        if isinstance(value, str):
            raise ValueError("Database timestamp strings must include a timezone")
        return parsed
    return parsed.astimezone(UTC).replace(tzinfo=None)


def timestamp(value: datetime) -> str:
    """向 JSON 边界输出带 UTC 时区的时间，避免浏览器将其误读为本地时间。"""
    return database_time(value).replace(tzinfo=UTC).isoformat(timespec="microseconds")
