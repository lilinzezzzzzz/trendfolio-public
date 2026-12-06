"""带上游时间戳的ETF未复权一分钟快照；仅在独立采集进程导入AKShare。"""

import argparse
import contextlib
import json
import re
import sys
from datetime import datetime
from typing import get_args

from ..config import SHANGHAI
from ..research_settings import MinuteInterface


def main() -> None:
    parser = argparse.ArgumentParser(description="按配置接口采集未复权一分钟快照")
    parser.add_argument("symbol")
    parser.add_argument("day")
    parser.add_argument("--interface", choices=get_args(MinuteInterface), required=True)
    args = parser.parse_args()
    symbol, day = args.symbol, args.day
    if not re.fullmatch(r"\d{6}", symbol):
        raise ValueError("symbol 必须为六位证券代码")
    datetime.strptime(day, "%Y-%m-%d")
    import akshare as ak

    with contextlib.redirect_stdout(sys.stderr):
        fetch = getattr(ak, args.interface)
        frame = fetch(
            symbol=symbol,
            period="1",
            adjust="",
            start_date=f"{day} 09:30:00",
            end_date=f"{day} 11:30:00",
        )
    records = [] if frame is None else frame.to_dict(orient="records")
    candidates = []
    for row in records:
        timestamp = datetime.fromisoformat(str(row["时间"])).replace(tzinfo=SHANGHAI)
        if timestamp.date().isoformat() == day and (9, 30) <= (
            timestamp.hour,
            timestamp.minute,
        ) <= (11, 30):
            candidates.append((timestamp, row))
    if not candidates:
        raise ValueError("上游未返回当日上午行情；不使用旧交易日替代")
    timestamp, row = max(candidates, key=lambda item: item[0])
    print(
        json.dumps(
            {
                "symbol": symbol,
                "price": str(row["收盘"]),
                "as_of": timestamp.isoformat(),
                "fetched_at": datetime.now(SHANGHAI).isoformat(),
                "adjustment": "raw",
                "source": f"akshare:{ak.__version__}:eastmoney:{args.interface}:1min",
                "timestamp_kind": "minute_bar_end",
                "final_daily_bar": False,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except (ImportError, KeyError, OSError, ValueError, TypeError, RuntimeError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
