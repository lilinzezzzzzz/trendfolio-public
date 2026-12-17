"""三时段报告规则。缺口影响报告中的动作，不修改已冻结的趋势。"""

from datetime import datetime
from typing import Any

from app.domain.market_time import midday_timestamp_valid, snapshot_matches
from app.domain.strategy import ACTION_LABELS
from app.schemas.market import CalendarInput
from app.schemas.workflow import AnalysisInput, IntradayInput

SLOTS = {"premarket": "盘前", "midday": "午间", "close": "收盘"}


def session_report(
    payload: AnalysisInput,
    bundle: dict[str, Any],
    source_context: dict[str, Any],
    *,
    now: datetime,
    in_window: bool,
    minimum_bars: int,
    snapshots: dict[str, dict[str, Any]] | None,
    sync_errors: list[str] | None,
    collection_result: dict[str, Any] | None,
) -> dict[str, Any]:
    warnings = list(sync_errors or [])
    for row in bundle["material_inventory"]["materials"]:
        if not row["analysis_ready"]:
            warnings.extend(f"{row['symbol']}：{reason}" for reason in row["reasons"])
    if not bundle["research_targets"]:
        warnings.append("尚未添加ETF研究标的")
    calendar = CalendarInput.model_validate(bundle["calendar"]) if bundle["calendar"] else None
    if not calendar or not calendar.coverage_start <= now.date() <= calendar.coverage_end:
        status = "needs_data"
        warnings.append("没有覆盖分析日期的已核实交易日历")
    elif now.date() not in calendar.sessions:
        status = "skipped"
        warnings.append("非交易日，保留资料但不生成当前仓位结论")
    elif not in_window:
        status = "outside_window"
        warnings.append("当前时间不在所选分析时段，不能事后冒充盘前或午间判断")
    else:
        status = "ready"
    for item in bundle["trends"]:
        warnings.extend(f"{item['symbol']}：{w}" for w in item["quality_warnings"])
        history = bundle["daily_evidence"][item["symbol"]]["qfq"]
        if (
            calendar
            and len(history) >= minimum_bars
            and history[-minimum_bars]["trade_date"] < calendar.coverage_start.isoformat()
        ):
            warnings.append(f"{item['symbol']}：日历未覆盖用于判断的{minimum_bars}日样本")
    if snapshots is None:
        snapshots = next(
            (
                r.get("intraday", {})
                for r in bundle["recent_reports"]
                if r["slot"] == "midday" and r["analysis_at"][:10] == now.date().isoformat()
            ),
            {},
        )
    validated = {}
    for symbol, value in snapshots.items():
        try:
            parsed = IntradayInput.model_validate(value)
            if not snapshot_matches(parsed, symbol, now):
                raise ValueError("报价代码或采集时间不合格")
            validated[symbol] = parsed.model_dump(mode="json")
        except ValueError:
            warnings.append(f"{symbol}：午间快照内容校验失败")
    snapshots = validated
    if payload.slot == "midday" and status == "ready":
        for item in bundle["trends"]:
            snapshot = snapshots.get(item["symbol"])
            if not snapshot:
                warnings.append(f"{item['symbol']}：缺少当日午间行情快照")
                continue
            timestamp = datetime.fromisoformat(snapshot["as_of"])
            if not midday_timestamp_valid(timestamp, snapshot["timestamp_kind"], now):
                warnings.append(f"{item['symbol']}：午间快照日期、时间或新鲜度不合格")
    if status == "ready" and warnings:
        status = "needs_data"
    previous = bundle["recent_reports"][0] if bundle["recent_reports"] else None
    previous_trends = {t["symbol"]: t for t in previous.get("trends", [])} if previous else {}
    changes = []
    trends = [dict(trend) for trend in bundle["trends"]]
    for item in trends:
        old = previous_trends.get(item["symbol"])
        changes.append(
            {
                "symbol": item["symbol"],
                "previous_report_id": previous["id"] if previous else None,
                "previous_state": old["state"] if old else None,
                "current_state": item["state"],
                "changed": item["state"] != old["state"] if old else None,
            }
        )
        if status != "ready":
            item["action"] = "await_data"
            item["action_label"] = ACTION_LABELS["await_data"]
    return {
        "kind": "session_analysis",
        **payload.model_dump(mode="json"),
        "status": status,
        "slot_label": SLOTS[payload.slot],
        "analysis_at": now.isoformat(),
        "strategy_version": "workflow-0.4.0",
        "quality_warnings": list(dict.fromkeys(warnings)),
        "context_version": source_context["context_version"],
        "material_source_version": bundle["material_inventory"]["evidence_revision"],
        "market_evidence_file": source_context["market_evidence_file"],
        "strategy": bundle["strategy"],
        "daily_calculation": bundle["daily_calculation"],
        "research_targets": bundle["research_targets"],
        "trends": trends,
        "intraday": snapshots,
        "changes": changes,
        "pending_plans": bundle["pending_plans"],
        "recent_notes": bundle["recent_notes"],
        "focus": {
            "premarket": "承接上次收盘判断，列出今日需验证的条件；隔夜新闻需Agent另行核实。",
            "midday": "用上午未收盘行情复核盘前判断，不将短时波动当成日线趋势确认。",
            "close": "核对最终日线、量价变化和关键条件，说明判断变化并留下下一交易日观察条件。",
        }[payload.slot],
        "limitations": [
            "规则分析未经回测；不含自动新闻、指数成分、估值研究或外部模型分析。",
            "原始日线与午间快照只作研究证据；不将qfq价格用于实际交易记账。",
        ],
        "collection": collection_result,
    }
