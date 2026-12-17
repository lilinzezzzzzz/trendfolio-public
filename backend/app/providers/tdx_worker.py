"""手动采集通达信 MAC 原生日线；不启动 SDK 的测速、缓存或后台任务。"""

import argparse
import asyncio
import json
import re
import sys
from datetime import date
from decimal import Decimal
from importlib.metadata import version
from typing import Any

from pytdxdata.models import Adjust, KlinePeriod
from pytdxdata.pool.connection import TdxConnection

from app.providers.tdx_kline import PAGE_SIZE
from app.providers.tdx_kline import VerifiedKlineCommand as DailyKlineCommand
from app.research_settings import TdxSettings
from app.schemas.market import MarketImport


async def read_series(
    connection: TdxConnection,
    symbol: str,
    start: date,
    end: date,
    adjustment: str,
) -> list[dict[str, str]]:
    market = 1 if symbol.startswith("5") else 0
    adjust = Adjust.NONE if adjustment == "raw" else Adjust.QFQ
    records: dict[date, dict[str, str]] = {}
    previous_oldest: date | None = None
    # 一天至多一条日线；额外一页容纳上游尚未收盘的当日K线。
    max_pages = ((end - start).days + 2 + PAGE_SIZE - 1) // PAGE_SIZE + 1
    for page in range(max_pages):
        rows = await connection.execute(
            DailyKlineCommand(market, symbol, KlinePeriod.DAY, adjust, page * PAGE_SIZE, PAGE_SIZE)
        )
        if not rows:
            raise ConnectionError(f"通达信节点未返回 {symbol} {adjustment} 第{page + 1}页日线")
        dates = [date(row.year, row.month, row.day) for row in rows]
        if len(set(dates)) != len(dates):
            raise ValueError("通达信返回重复交易日")
        if previous_oldest is not None and max(dates) >= previous_oldest:
            raise ValueError("通达信分页未向历史推进，停止保存不完整样本")
        previous_oldest = min(dates)
        for day, row in zip(dates, rows, strict=True):
            if row.market != market or row.code != symbol:
                raise ValueError("通达信返回的市场或证券代码不匹配")
            if not start <= day <= end:
                continue
            # 协议使用 float32；ETF 价格保留六位小数，消除二进制表示尾差。
            prices = {
                name: str(Decimal(str(getattr(row, name))).quantize(Decimal("0.000001")))
                for name in ("open", "high", "low", "close")
            }
            records[day] = {
                "trade_date": day.isoformat(),
                "adjustment": adjustment,
                **prices,
                "volume": str(row.vol),  # MAC 协议 ETF 成交量为股，保留来源单位。
            }
        if min(dates) <= start or len(rows) < PAGE_SIZE:
            break
    else:
        raise ValueError("通达信分页超过请求范围预算，未取得完整历史窗口")
    if not records:
        raise ValueError(f"通达信未返回 {symbol} {adjustment} 的已收盘日线")
    return [records[day] for day in sorted(records)]


async def collect(symbol: str, start: date, end: date, settings: TdxSettings) -> dict[str, Any]:
    failures = []
    for server in settings.servers:
        connection = TdxConnection(server.host, server.port, settings.timeout_seconds)
        try:
            await connection.connect()
            raw = await read_series(connection, symbol, start, end, "raw")
            qfq = await read_series(connection, symbol, start, end, "qfq")
            if [row["trade_date"] for row in raw] != [row["trade_date"] for row in qfq]:
                raise ValueError("通达信 raw/qfq 交易日不一致，拒绝拼接样本")
            payload = {
                "source": (
                    f"tdx:pytdxdata:{version('pytdxdata')}:mac_daily:"
                    f"{server.host}:{server.port}:volume_shares"
                ),
                "bars": raw + qfq,
            }
            MarketImport.model_validate(payload)
            return payload
        except (OSError, TimeoutError) as exc:
            # 同一节点必须完整提供两种口径；网络失败换节点时丢弃该节点的全部结果。
            failures.append(f"{server.host}:{server.port} {type(exc).__name__}: {exc}")
        finally:
            await connection.close()
    raise ConnectionError("通达信配置节点均不可用：" + "；".join(failures))


def main() -> None:
    parser = argparse.ArgumentParser(description="采集通达信原生成对 raw/qfq 日线")
    parser.add_argument("symbol")
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("--interface", choices=["tdx_mac_daily"], required=True)
    parser.add_argument("--connection", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[15]\d{5}", args.symbol):
        raise ValueError("通达信日线入口仅支持沪深ETF代码（1/5开头）")
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    if start > end:
        raise ValueError("历史窗口开始日期晚于结束日期")
    settings = TdxSettings.model_validate_json(args.connection)
    print(json.dumps(asyncio.run(collect(args.symbol, start, end, settings)), ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            json.dumps(
                {"error": f"{type(exc).__name__}: {exc}", "retryable": isinstance(exc, OSError)}
            ),
            file=sys.stderr,
        )
        raise SystemExit(1) from None
