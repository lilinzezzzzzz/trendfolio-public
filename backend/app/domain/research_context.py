"""比较冻结上下文并生成当前研究缺口。"""

from typing import Any


def context_changes(current: dict[str, Any], previous: dict[str, Any] | None) -> dict[str, Any]:
    previous = previous or {}
    old_targets = {t["symbol"]: t for t in previous.get("research_targets", [])}
    targets = {t["symbol"]: t for t in current["research_targets"]}
    old_materials = {
        r["symbol"]: r for r in previous.get("material_inventory", {}).get("materials", [])
    }
    changed = [
        r["symbol"]
        for r in current["material_inventory"]["materials"]
        if r["symbol"] in old_materials
        and (
            r["revision"] != old_materials[r["symbol"]]["revision"]
            or r["state"] != old_materials[r["symbol"]]["state"]
        )
    ]
    old_notes = {note["id"] for note in previous.get("recent_notes", [])}
    previous_strategy = previous.get("strategy", {})
    return {
        "previous_context_version": previous.get("context_version"),
        "strategy_changed": (
            current["strategy"].get("id"),
            current["strategy"]["revision"],
            current.get("daily_calculation", {}).get("revision"),
        )
        != (
            previous_strategy.get("id"),
            previous_strategy.get("revision"),
            previous.get("daily_calculation", {}).get("revision"),
        ),
        "previous_strategy_revision": previous_strategy.get("revision"),
        "added_targets": sorted(targets.keys() - old_targets.keys()),
        "removed_targets": sorted(old_targets.keys() - targets.keys()),
        "updated_materials": changed,
        "updated_hithink": sorted(
            symbol
            for symbol in targets
            if current.get("hithink", {}).get(symbol) != previous.get("hithink", {}).get(symbol)
        ),
        "new_note_ids": [
            note["id"] for note in current["recent_notes"] if note["id"] not in old_notes
        ],
    }


def research_context(
    raw: dict[str, Any],
    previous: dict[str, Any] | None,
    *,
    minimum_bars: int,
    note_limit: int,
) -> dict[str, Any]:
    payload = dict(raw)
    payload["context_changes"] = context_changes(raw, previous)
    payload["data_gaps"] = [
        {
            "symbol": row["symbol"],
            "reason": reason,
            "action": "calendar"
            if not row["calendar_ready"]
            else "fetch"
            if row["needs_fetch"]
            else "wait"
            if raw["strategy"].get("id") == "default" and row["qfq"]["rows"] < minimum_bars
            else "verify",
        }
        for row in raw["material_inventory"]["materials"]
        for reason in row["reasons"]
    ]
    payload["data_gaps"].extend(
        {"symbol": symbol, "reason": warning, "action": "verify", "blocking": False}
        for symbol, evidence in raw.get("hithink", {}).items()
        for warning in evidence["warnings"]
    )
    if not raw["research_targets"]:
        payload["data_gaps"].append(
            {"symbol": None, "reason": "请先添加研究标的", "action": "add_target"}
        )
    payload["research_brief"] = {
        "objective": "依据已核实的日线、量价与关键条件研究观察列表中的ETF，并承接已有判断。",
        "scope": "本地行情、交易日历和已归档研究记录；新闻公告等外部证据仍需按需核实。",
        "recent_note_ids": [note["id"] for note in raw["recent_notes"][:note_limit]],
        "observation_conditions": "按所选策略的 Markdown 核对观察条件、证据和缺口。",
    }
    return payload
