"""快照时效验证专用入口，不创建应用、数据库会话或定时任务。"""

import argparse
import asyncio
import json
import os
import sys
from typing import Any

import httpx

from app.config import CONFIG_FILE, Settings, load_settings
from app.domain.snapshot_validation import SOURCES, STATIC, SYMBOLS, WINDOWS, slots, summarize
from app.errors import DomainError
from app.infrastructure.files import file_lock
from app.infrastructure.snapshot_validation import ROOT, ValidationArchive, safe
from app.providers.calendar import verified_calendar
from app.providers.hithink import load_hithink_key
from app.providers.snapshot_validation import SnapshotSources
from app.providers.volume_price import MinuteSources, market_client
from app.services.snapshot_validation import SnapshotValidation, local_now, schedule


def display(value: float | None, unit: str = "") -> str:
    return "—" if value is None else f"{value:g}{unit}"


def render(run: str, results: dict[str, Any]) -> str:
    lines = [
        f"# ETF 快照时效验证 · {run}",
        "",
        "同花顺金融数据 API 与腾讯、新浪同步采样。时间均为北京时间，首轮与重试分开统计。",
        "跟随延迟为 5 秒采样粒度下的相对观测，快照时间不代表成交时间。静态点不计入动态统计。",
        "未匹配事件不计入跟随分位数。样本不足时不判优，不自动调整主源。",
        "同花顺累计成交量暂按份计，腾讯手数乘 100。单位和取整差异须另行核实。",
        "",
    ]
    for symbol, item in results.items():
        within = item["within_tick_rate"]
        percent = display(round(within * 100, 2) if within is not None else None, "%")
        lines.extend(
            [
                f"## {symbol} · {item['verdict']}",
                "",
                f"连续竞价采样 {item['rounds']}/{item['planned']} 轮，"
                f"有效共识 {item['consensus']} 轮。"
                f"价差不超过一档的比例 {percent}。",
                f"跟随事件 {item['events']} 次，未匹配 {item['unmatched']} 次，"
                f"P95 为 {display(item['follow_s']['p95'], ' 秒')}。"
                f"疑似停滞 {len(item['stalls'])} 段，昨收差异 {item['previous_mismatches']} 次。",
                "",
                "| 来源 | 首轮成功 | 重试成功/次数 | 请求 P50 / P95 (ms) | 时间戳差 P95 (s) |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for name in SOURCES:
            stats = item["sources"][name]
            latency = stats["elapsed_ms"]
            lines.append(
                f"| {name} | {stats['first_success']}/{item['rounds']} | "
                f"{stats['retry_success']}/{stats['retry_count']} | "
                f"{display(latency['p50'])} / {display(latency['p95'])} | "
                f"{display(stats['timestamp_age_s']['p95'])} |"
            )
        lines.extend(
            [
                "",
                "| 窗口 | 实采 | 有效共识 | 分钟收价一致/可比/计划 | 价域外次数或静态收价差 |",
                "|---|---:|---:|---:|---|",
            ]
        )
        label_notes = []
        for window, stats in item["windows"].items():
            noon = stats["minutes"].get("11:30", {})
            if "tdx_label" in noon:
                label = noon["tdx_label"]
                if label is None:
                    label_notes.append(f"- {window} 窗口：通达信 11:30 标签依据未记录。")
                elif label.get("confirmed_by") == "eastmoney":
                    label_notes.append(
                        f"- {window} 窗口：通达信 {label['tdx_original_label']} → "
                        f"{label['effective_label']}，经东方财富 K 线核对开高低收及量额。"
                        "两源的时间标签非独立证据，表中仍按实际收价比较。"
                    )
                else:
                    label_notes.append(f"- {window} 窗口：通达信原生 11:30 标签。")
            checks = list(stats["minutes"].values())
            equal = [row["close_match"] for row in checks if "close_match" in row]
            outside = sum(len(row.get("outside", [])) for row in checks)
            result = str(outside) if any(row.get("checked") for row in checks) else "—"
            if window in STATIC:
                gaps = checks[0].get("close_differences", {})
                result = "、".join(f"{k} {v:+g}" for k, v in gaps.items()) or "—"
            lines.append(
                f"| {window} | {stats['rounds']} | {stats['consensus']} | "
                f"{sum(equal)}/{len(equal)}/{len(checks)} | {result} |"
            )
        lines.append("")
        lines.extend(label_notes)
        for name in SOURCES:
            stats = item["sources"][name]
            if stats["errors"]:
                errors = "、".join(f"{k} × {v}" for k, v in stats["errors"].items())
                lines.append(f"- {name} 首轮异常为 {errors}。")
        if item["missing_static"]:
            lines.append(f"- 静态核验漏采：{'、'.join(item['missing_static'])}。")
        for window, errors in item["static_errors"].items():
            for name, issues in errors.items():
                reasons = "、".join(
                    "跨日（wrong_day）" if key == "wrong_day" else key for key in issues
                )
                lines.append(f"- {window} 静态核验异常：{name} {reasons}。")
        missing = item["missing_minutes"]
        if any(missing.values()):
            lines.append(
                f"- 分钟缺项按窗口计，通达信 {missing['tdx']}、东方财富 {missing['eastmoney']}。"
            )
        if "lunch" in item:
            lunch = item["lunch"]
            advance = "发生变化" if lunch["timestamp_changed"] else "未变化"
            fields = "、".join(lunch["market_fields_changed"]) or "无"
            lines.append(f"- 午休期间同花顺时间戳{advance}，变动的行情字段为 {fields}。")
        lines.append("")
    return "\n".join(lines)


def report(archive: ValidationArchive) -> int:
    windows, samples, minutes = archive.load()
    results = summarize(windows, samples, minutes)
    archive.publish(results, render(str(archive.path.relative_to(ROOT)), results))
    print(archive.path / "report.md")
    return 0 if samples else 2


async def run(settings: Settings, command: str, window: str | None, batch: str | None) -> int:
    research = settings.research
    if command == "report":
        archive = ValidationArchive.open(research.storage, batch)
        async with file_lock(safe(ROOT / ".validation.lock")):
            return report(archive)
    now = local_now()
    calendar = verified_calendar(now.year)
    windows = schedule(now, window)
    config = research.data.sources.hithink
    key = load_hithink_key(config)
    path = safe(ROOT)
    if path.exists() and not path.is_dir():
        raise ValueError("验证目录不可用")
    if not os.access(next(p for p in (path, *path.parents) if p.exists()), os.W_OK):
        raise ValueError("验证目录不可写")
    remaining = sum(
        (slot - now).total_seconds() > -1 for name in windows for slot in slots(now.date(), name)
    )
    print(
        json.dumps(
            {
                "now": now.isoformat(),
                "calendar": calendar.source,
                "trading_day": now.date() in calendar.sessions,
                "remaining_windows": windows,
                "symbols": SYMBOLS,
                "hithink_first_requests": remaining * len(SYMBOLS),
                "credentials": "本地格式有效，未核验在线权限与额度",
                "directory": str(path),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    if command == "check":
        return 0
    if not windows:
        raise DomainError("今天没有可执行的采样窗口")
    async with (
        file_lock(safe(ROOT / ".validation.lock")),
        httpx.AsyncClient(timeout=2, trust_env=False, follow_redirects=False) as client,
        market_client(research.data) as minute_client,
    ):
        archive = ValidationArchive.create(research.storage, now, windows, calendar.source)
        print(archive.path, flush=True)
        minutes = MinuteSources(
            research.data,
            minute_client,
            archive.storage,
            refresh=True,
            bounded=True,
        )
        sources = SnapshotSources(research.data, client, minutes, key)
        await SnapshotValidation(sources, archive).run(windows)
        return report(archive)


def main() -> int:
    parser = argparse.ArgumentParser(description="独立 ETF 快照时效验证")
    parser.add_argument("command", choices=("check", "validate", "report"))
    parser.add_argument(
        "--window", choices=sorted(WINDOWS + STATIC), default=os.getenv("WINDOW") or None
    )
    parser.add_argument("--run", default=os.getenv("RUN") or None)
    args = parser.parse_args()
    try:
        return asyncio.run(run(load_settings(CONFIG_FILE), args.command, args.window, args.run))
    except KeyboardInterrupt:
        print("已中止，保留已完成的样本。", file=sys.stderr)
        return 130
    except BlockingIOError:
        print("已有验证正在进行。", file=sys.stderr)
    except DomainError as exc:
        print(str(exc), file=sys.stderr)
    except OSError, ValueError, TypeError, KeyError:
        print("请检查配置、采样时间、批次路径或归档完整性。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
