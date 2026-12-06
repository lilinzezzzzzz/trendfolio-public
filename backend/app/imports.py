"""外部文件格式解析，不依赖业务 Service 或 HTTP。"""

import csv
import io

from app.errors import DomainError
from app.schemas import MarketImport


def parse_market_csv(text: str, source: str) -> MarketImport:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    required = {"trade_date", "adjustment", "open", "high", "low", "close", "volume"}
    if not reader.fieldnames or set(reader.fieldnames) != required:
        raise DomainError("CSV列必须为 trade_date,adjustment,open,high,low,close,volume")
    return MarketImport.model_validate({"source": source, "bars": list(reader)})
