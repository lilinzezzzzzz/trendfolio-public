"""行情批次修订标识，支持跨进程资料与上下文缓存失效。"""

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import ModelMixin


class MarketVersion(ModelMixin):
    __tablename__ = "market_versions"
    # 逻辑关联 daily_bars.symbol，不删除或级联修改历史行情。
    symbol: Mapped[str] = mapped_column(String(6), unique=True)
    revision: Mapped[int] = mapped_column(Integer)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
