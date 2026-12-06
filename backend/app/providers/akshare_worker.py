"""在独立进程中运行可选的网络适配器；标准输出仅含 JSON，不静默回退到模拟数据。

接口文档：https://akshare.akfamily.xyz/data/fund/fund_public.html
"""

import argparse
import contextlib
import json
import re
import sys
from typing import get_args

from app.research_settings import AkshareDailyInterface


def main() -> None:
    parser = argparse.ArgumentParser(description="按配置接口采集成对 raw/qfq 日线")
    parser.add_argument("symbol")
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("--interface", choices=get_args(AkshareDailyInterface), required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"\d{6}", args.symbol):
        raise ValueError("symbol 必须为六位证券代码")
    try:
        import akshare as ak
    except ImportError as exc:
        raise RuntimeError(
            "行情依赖未安装。请在项目根目录执行 uv sync --directory backend --frozen，"
            "也可使用CSV导入。"
        ) from exc
    # 接口名经 argparse 白名单校验后才解析，不能调用任意 AKShare 属性。
    fetch = getattr(ak, args.interface)
    records = []
    with contextlib.redirect_stdout(sys.stderr):
        for adjustment, remote_adjustment in [("raw", ""), ("qfq", "qfq")]:
            frame = fetch(
                symbol=args.symbol,
                period="daily",
                start_date=args.start,
                end_date=args.end,
                adjust=remote_adjustment,
            )
            if frame is None or frame.empty:
                raise RuntimeError(f"{args.symbol} {adjustment} 上游返回空数据")
            for row in frame.to_dict(orient="records"):
                records.append(
                    {
                        "trade_date": str(row["日期"])[:10],
                        "adjustment": adjustment,
                        "open": str(row["开盘"]),
                        "high": str(row["最高"]),
                        "low": str(row["最低"]),
                        "close": str(row["收盘"]),
                        "volume": str(row["成交量"]),
                    }
                )
    print(
        json.dumps(
            {"source": f"akshare:{ak.__version__}:eastmoney:{args.interface}", "bars": records},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        retryable = (
            type(exc).__name__ in {"ConnectionError", "Timeout", "ConnectTimeout", "ReadTimeout"}
            or status == 429
            or (isinstance(status, int) and status >= 500)
        )
        print(
            json.dumps({"error": f"{type(exc).__name__}: {exc}", "retryable": retryable}),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
