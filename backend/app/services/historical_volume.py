"""扩展冻结的两日分钟线，按同源、同节点、同单位补取前 20 个交易日。"""

from datetime import date, datetime

import httpx

from app.config import SHANGHAI
from app.domain.volume_windows import HISTORY_PERIODS
from app.infrastructure.minute_cache import content_hash
from app.providers.volume_price import MinuteSources
from app.services.volume_price import window_minutes


def history_days(context: dict, day: str) -> list[str]:
    sessions = context["calendar"]["sessions"]
    if sessions != sorted(set(sessions)):
        raise ValueError("冻结交易日历顺序或唯一性无效")
    pos = sessions.index(day)
    selected = sessions[max(0, pos - max(HISTORY_PERIODS)) : pos]
    return [date.fromisoformat(s).isoformat() for s in selected]


async def expand_minutes(
    sources: MinuteSources,
    evidence: dict,
    days: list[str],
    changes: list[str] | None,
    *,
    swing: dict[str, list[str]] | None = None,
) -> dict:
    binding = evidence["binding"]
    symbol, today = binding["symbol"], binding["trade_date"]
    times = evidence["continuous_minutes"]
    target = evidence.get("target") or {}
    source = target.get("source", "")
    feed = target.get("feed")
    data = {
        "source": source,
        "feed": feed,
        "secid": target.get("secid"),
        "sessions": {},
        "auctions": {},
        "source_gaps": {},
        "lunch_label_checks": {},
        "fetched_at_by_day": {},
    }
    gaps = data["source_gaps"]
    missing: dict[str, list[str]] = {}
    ranges = swing or {}

    def add_day(batch: dict, day: str, wanted: list[str]) -> None:
        rows = batch["sessions"].get(day, {})
        data["sessions"][day] = {t: rows[t] for t in wanted if t in rows}
        for key in ("auctions", "source_gaps", "lunch_label_checks"):
            if day in batch.get(key, {}):
                data[key][day] = batch[key][day]
        if rows and day in gaps:
            # 主源可能携带连接地址或 HTTP 错误正文，公开指标只暴露缺口类别。
            gaps[day] = "开盘竞价待核实" if day not in data["auctions"] else "分钟校验未通过"
        data["fetched_at_by_day"][day] = batch.get("fetched_at_by_day", {}).get(
            day, batch.get("fetched_at")
        )

    for day in sorted({*days, *ranges, today}):
        if day != today and changes is None:
            gaps[day] = "缺少份额变更口径"
        elif day != today and any(day < event <= today for event in changes or []):
            gaps[day] = "跨份额变更，成交量不可比"
        elif not target:
            gaps[day] = "主证据缺少标的分钟行情"
        else:
            end = ranges[day][-1] if day in ranges else times[-1]
            if day in target.get("sessions", {}):
                add_day(target, day, times)
                if end <= times[-1]:
                    continue
            if day == today:
                gaps[day] = "主证据缺少标的分钟行情"
            else:
                missing.setdefault(end, []).append(day)
    for end, batch_days in missing.items():
        # 首日虽可能只取下午，历史补采仍须按完整时钟校验开盘及午休。
        wanted = times
        if end != times[-1]:
            _, wanted = window_minutes(
                date.fromisoformat(batch_days[-1]),
                "close",
                None,
                datetime.fromisoformat(today).replace(tzinfo=SHANGHAI),
                symbol,
            )
        try:
            if source.startswith("tdx:") and feed:
                batch = await sources.tdx(symbol, batch_days, wanted, history_feed=feed)
            elif source.endswith("/trends2/get"):
                batch = await sources.eastmoney(target["secid"], batch_days, wanted, trends=True)
            else:
                raise ValueError("来源无法核实开盘竞价或节点")
            if any(target.get(k) != batch.get(k) for k in ("source", "feed", "secid")):
                raise ValueError("与主证据来源不一致")
            for day in batch_days:
                if day in data["sessions"]:
                    # 扩窗不能用后来取得的不同版本改写已冻结的上一日同窗。
                    rows = batch["sessions"].get(day, {})
                    # 竞价明细在内存中为元组，冻结文件读回后为列表，按 JSON 比对。
                    frozen = content_hash({"auction": data["auctions"].get(day)})
                    expanded = content_hash({"auction": batch["auctions"].get(day)})
                    if frozen != expanded or any(
                        rows.get(t) != row for t, row in data["sessions"][day].items()
                    ):
                        gaps[day] = "波段补采与冻结同窗不符"
                        continue
                add_day(batch, day, wanted)
        except (ValueError, RuntimeError, OSError, httpx.HTTPError) as exc:
            for day in batch_days:
                gaps[day] = f"同源历史分钟不可用：{type(exc).__name__}"
    return data
