"""ETF 分钟与对照行情的选源、降级和覆盖校验。"""

import re

import httpx

from app.domain.volume_price import summarize
from app.providers.volume_price import MinuteSources
from app.research_settings import DataSettings


def market_client(settings: DataSettings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.sources.eastmoney.timeout_seconds,
        headers={"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"},
    )


def etf_secid(symbol: str) -> str:
    if not re.fullmatch(r"[15][0-9]{5}", symbol):
        raise ValueError("仅支持沪深上市 ETF 的六位代码")
    return f"{int(symbol.startswith('5'))}.{symbol}"


def _has_opening_prices(data: dict, days: list[str], first_minute: str) -> bool:
    for day in days:
        row = data["sessions"].get(day, {}).get(first_minute)
        if not row or row.get("open") is None or row["open"] <= 0:
            return False
    return True


async def target_minutes(
    sources: MinuteSources,
    symbol: str,
    days: list[str],
    times: list[str],
    basis_changes: list[str] | None,
    observation: list[str],
) -> tuple[dict | None, dict | None, list[str]]:
    errors = []
    candidates = []
    deferred_open_gap: str | None = None
    for provider in ("tdx", "eastmoney"):
        try:
            if provider == "eastmoney":
                data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=True)
            else:
                data = await sources.tdx(symbol, days, observation)
            summary = summarize(data, days, times, basis_changes)
            candidates.append((data, summary))
            if (
                summary["relative_volume"] is not None
                and observation[-1] in data["sessions"][days[-1]]
            ):
                if _has_opening_prices(data, days, times[0]):
                    return data, summary, errors
                deferred_open_gap = f"{provider}：历史日首分钟开盘价缺失（保留同源量比与当日价格）"
                continue
            errors.append(f"{provider}：完整同源窗口不足")
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"{provider}：{exc}")
    if deferred_open_gap:
        errors.append(deferred_open_gap)
    if not any(all(t in data["sessions"][days[-1]] for t in observation) for data, _ in candidates):
        try:
            data = await sources.eastmoney(etf_secid(symbol), days, observation, trends=False)
            # kline 的首分钟可能合并竞价，单独保留 OHLC，量比留待核实。
            data["auctions"] = {}
            candidates.append((data, summarize(data, days, times, basis_changes)))
        except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(f"东财分钟 K 线：{exc}")
    if not candidates:
        return None, None, errors
    data, summary = max(
        candidates,
        key=lambda pair: (
            "reason" not in pair[1]["windows"][days[-1]],
            _has_opening_prices(pair[0], days, times[0]),
            len(pair[0]["sessions"].get(days[-1], {})),
            pair[1]["previous_volume_shares"] is not None,
        ),
    )
    return data, summary, errors


def _validate_benchmark_rows(rows: dict, times: list[str]) -> dict[str, dict[str, float]]:
    missing = [minute for minute in times if minute not in rows]
    if missing:
        raise ValueError(f"对照分钟覆盖不完整，缺 {len(missing)} 分钟，首个缺口 {missing[0]}")
    opening = rows[times[0]].get("open")
    if opening is None or opening <= 0:
        raise ValueError("对照首分钟开盘价缺失")
    # 对照指数与 ETF 的量额单位可不同。只保留核实的对照价格。
    return {t: {k: rows[t][k] for k in ("open", "close", "high", "low")} for t in times}


async def benchmark_minutes(
    sources: MinuteSources, index: str | None, peers: list[str], day: str, times: list[str]
) -> tuple[dict | None, list[str]]:
    errors = [] if index else ["缺少已核实的指数行情映射"]
    for secid in ([index] if index else []) + peers:
        primary_error = ""
        for trends in (False, True):
            try:
                data = await sources.eastmoney(secid, [day], times, trends=trends)
                prices = _validate_benchmark_rows(data["sessions"][day], times)
            except (OSError, httpx.HTTPError, RuntimeError, ValueError) as exc:
                if not trends:
                    primary_error = str(exc)
                elif str(exc) == primary_error:
                    errors.append(f"{secid}：{primary_error}")
                else:
                    errors.append(
                        f"{secid}：push2 kline（{primary_error}）；push2his trends2（{exc}）"
                    )
                continue
            result = {
                "kind": "index" if secid == index else "peer_etf",
                "secid": secid,
                "source": data["source"],
            }
            if trends:
                errors.append(
                    f"{secid}：push2 kline 失败（{primary_error}），已降级至 push2his trends2"
                )
                result["fallback_from"] = "push2_kline"
            result.update(fetched_at=data["fetched_at"], prices=prices)
            return result, errors
    return None, errors
