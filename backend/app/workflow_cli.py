"""无需启动HTTP服务的手动研究、真实账本和报告入口。"""

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from .composition import create_services
from .config import (
    CONFIG_FILE,
    SHANGHAI,
    Settings,
    load_settings,
    resolve_project_path,
    use_settings,
)
from .errors import AppError, DomainError
from .infrastructure.files import FileStorage
from .research_runtime import research_session
from .research_settings import config_path
from .schemas import EntryInput
from .schemas.portfolio import HoldingsSnapshotInput
from .schemas.research_targets import ResearchTargetInput
from .schemas.workflow import AnalysisInput, NoteInput
from .services.intraday_archive import read_archive
from .services.intraday_metrics import collect_metrics
from .services.strategy import StrategyService
from .services.swing import swing_window
from .services.volume_price import (
    collect_supplemental,
    collect_window,
    etf_secid,
    select_context,
    window_minutes,
)
from .services.workflow import SLOTS


async def run_command(args: argparse.Namespace, settings: Settings) -> int:
    if args.command == "config":
        output = {
            "path": str(config_path()),
            "settings": settings.research.model_dump(),
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    if args.command == "volume-price":
        etf_secid(args.symbol)
        now = datetime.now(SHANGHAI)
        cutoff, times = window_minutes(args.date, args.slot, args.cutoff, now, args.symbol)
        async with research_session(settings) as session:
            workflow = create_services(session, settings).workflow
            context = await select_context(workflow, args.symbol, cutoff, args.context_version)
        swing = swing_window(
            context["calendar"]["sessions"],
            args.symbol,
            cutoff,
            times,
            getattr(args, "swing_start", None),
            getattr(args, "swing_confirmed_at", None),
        )
        extended = getattr(args, "intraday_metrics", False) or swing is not None
        supplemental = getattr(args, "supplemental", False)
        history = extended or getattr(args, "historical_volume", False)
        output = await collect_window(
            settings,
            context,
            args.symbol,
            args.date,
            args.slot,
            args.cutoff,
            args.refresh,
            now=now,
            for_metrics=history,
        )
        if history:
            await collect_metrics(
                settings,
                context,
                output,
                extended=extended,
                refresh=args.refresh,
                live=args.slot == "intraday" and args.cutoff is None and not supplemental,
                swing=swing,
            )
        if supplemental:
            evidence_path = Path(output["evidence_file"])
            evidence = json.loads(evidence_path.read_text())
            ticks = None
            if extended:
                attachment = output["metrics"]
                raw = Path(attachment["evidence_file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != attachment["evidence_sha256"]:
                    raise ValueError("指标附件指纹不符")
                ticks = json.loads(raw)["tick_evidence"]["current"] or None
                if ticks and args.slot == "close":
                    ticks = ticks.get("full_session")
            output["supplemental"] = await collect_supplemental(
                settings,
                evidence,
                evidence_path,
                refresh=args.refresh,
                metric_ticks=ticks,
            )
        if extended:
            storage = FileStorage(settings.research.storage_path(), settings.research.storage)
            archive = read_archive(storage, args.symbol, args.date)
            output["quote_replay"] = {
                "scope": "当日独立报价时点，不代替指标截止时点",
                "quotes": [q.model_dump(mode="json") for q in archive.quotes],
                "gaps": archive.gaps if archive.quotes else [*archive.gaps, "当日无可核实快照"],
            }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0 if output["status"] == "ready" else 2
    async with research_session(settings) as session:
        services = create_services(session, settings)
        if args.command == "strategy":
            document = await StrategyService(session).detail(
                getattr(args, "strategy_id", "default")
            )
            print(document.markdown)
            return 0
        if args.command in {"context", "prepare"}:
            selection = {
                "strategy_id": getattr(args, "strategy_id", "default"),
                "symbols": getattr(args, "symbol", None),
            }
            collection = None
            if args.command == "prepare" and args.fetch_missing:
                _, targets = await services.workflow.selection(**selection)
                collection = await services.workflow_data.sync(
                    symbols=[t["symbol"] for t in targets]
                )
            prepared = await services.workflow.prepare_context(**selection)
            output = {
                "path": str(services.workflow.storage_directory() / "current_context.json"),
                "frozen_path": str(
                    services.workflow.storage_directory()
                    / "contexts"
                    / (prepared["context_version"] + ".json")
                ),
                "context_version": prepared["context_version"],
                "reused": prepared["context_cache"]["reused"],
                "status": prepared["material_inventory"]["status"],
                "collection": collection,
            }
        elif args.command == "targets":
            output = {"research_targets": await services.targets.list()}
        elif args.command == "target-add":
            target, created = await services.targets.add(
                ResearchTargetInput(symbol=args.symbol, name=args.name)
            )
            output = {
                "target": target,
                "created": created,
                "context_warning": await services.workflow.refresh_after_write(),
            }
        elif args.command == "target-remove":
            output = {
                "removed": await services.targets.remove(args.symbol),
                "context_warning": await services.workflow.refresh_after_write(),
            }
        elif args.command == "record":
            if not args.confirm_executed:
                raise DomainError("仅接受实际发生的记录，请核对后明确传入 --confirm-executed")
            payload = EntryInput.model_validate_json(resolve_project_path(args.file).read_text())
            row, created = await services.portfolio.add_entry(payload)
            output = {
                "entry_id": row.id,
                "created": created,
                "context_warning": await services.workflow.refresh_after_write(),
            }
        elif args.command == "holdings":
            if not args.confirm_current:
                raise DomainError("最新持仓须经用户明确确认；请传入 --confirm-current")
            payload = HoldingsSnapshotInput.model_validate_json(
                resolve_project_path(args.file).read_text()
            )
            private_root = resolve_project_path("private").resolve()
            for evidence in payload.evidence:
                path = resolve_project_path(evidence.path).resolve()
                if not path.is_relative_to(private_root):
                    raise DomainError("持仓原始证据必须位于 private/ 内")
                if hashlib.sha256(path.read_bytes()).hexdigest() != evidence.sha256:
                    raise DomainError("持仓原始证据与已确认的SHA256不符")
            snapshot_id, created = await services.portfolio.accept_holdings_snapshot(payload)
            output = {
                "snapshot_id": str(snapshot_id),
                "created": created,
                "context_warning": await services.workflow.refresh_after_write(),
            }
        elif args.command == "note":
            payload = NoteInput.model_validate_json(resolve_project_path(args.file).read_text())
            output = await services.workflow.add_note(payload)
        elif args.command == "sync":
            output = (
                await services.workflow_data.sync(force=True)
                if getattr(args, "force", False)
                else await services.workflow_data.sync()
            )
            await services.workflow.export_context()
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 2 if output["errors"] else 0
        else:
            synced = {"snapshots": None, "errors": []}
            if not args.offline:
                synced = await services.workflow_data.sync(args.slot)
            request = AnalysisInput(slot=args.slot, request_id=args.request_id or str(uuid4()))
            result = await services.workflow.analyze_session(
                request,
                snapshots=synced["snapshots"],
                sync_errors=synced["errors"],
                collection_result=synced if not args.offline else None,
            )
            item = result["report"]
            output = {
                "id": item["id"],
                "slot": item["slot"],
                "status": item["status"],
                "quality_warnings": item["quality_warnings"],
                "context_warning": result["context_warning"],
                "context_path": str(services.workflow.storage_directory() / "current_context.json"),
            }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    if args.command == "prepare" and args.fetch_missing and output["status"] != "ready":
        return 2
    return 2 if args.command == "analyze" and output["status"] not in {"ready", "skipped"} else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Trendfolio 手动研究与本地上下文")
    parser.add_argument("--config", type=Path, default=CONFIG_FILE)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("config", "targets"):
        commands.add_parser(command)
    commands.add_parser("strategy").add_argument("--strategy-id", default="default")
    prepare = commands.add_parser("prepare")
    for command in (commands.add_parser("context"), prepare):
        command.add_argument("--strategy-id", default="default")
        command.add_argument("--symbol", action="append")
    prepare.add_argument("--fetch-missing", action="store_true")
    volume = commands.add_parser("volume-price", help="采集单标的一个时段的分钟线并冻结量价证据")
    volume.add_argument("--symbol", required=True)
    volume.add_argument("--date", type=date.fromisoformat, required=True, help="交易日 YYYY-MM-DD")
    volume.add_argument("--slot", choices=("intraday", "midday", "close"), required=True)
    volume.add_argument("--cutoff", help="盘中窗口截止 HH:MM（北京时间）")
    volume.add_argument("--context-version", help="绑定指定冻结上下文，历史复盘优先用目标时点版本")
    volume.add_argument("--refresh", action="store_true", help="重新取证并新建归档")
    volume.add_argument(
        "--historical-volume",
        action="store_true",
        help="补取前 5 / 20 个交易日同窗成交量并冻结独立附件",
    )
    volume.add_argument(
        "--intraday-metrics",
        action="store_true",
        help="含历史同窗、份额与换手率、价格动量、连续量能、主动成交、密集区及快照",
    )
    volume.add_argument(
        "--swing-start",
        help="波段首个计入的连续竞价分钟 YYYY-MM-DDTHH:MM，自动启用完整指标",
    )
    volume.add_argument(
        "--swing-confirmed-at",
        help="波段确认时点 YYYY-MM-DDTHH:MM，与 --swing-start 配对使用（北京时间）",
    )
    volume.add_argument(
        "--supplemental",
        action="store_true",
        help="同步采集标准补充交叉验证资料并写入 supplemental-evidence.json",
    )
    sync = commands.add_parser("sync")
    sync.add_argument("--force", action="store_true")
    add_target = commands.add_parser("target-add")
    add_target.add_argument("symbol")
    add_target.add_argument("name")
    remove_target = commands.add_parser("target-remove")
    remove_target.add_argument("symbol")
    analyze = commands.add_parser("analyze")
    analyze.add_argument("--slot", choices=list(SLOTS), required=True)
    analyze.add_argument("--offline", action="store_true")
    analyze.add_argument("--request-id")
    record = commands.add_parser("record")
    record.add_argument("file", type=Path)
    record.add_argument("--confirm-executed", action="store_true")
    holdings = commands.add_parser("holdings")
    holdings.add_argument("file", type=Path)
    holdings.add_argument("--confirm-current", action="store_true")
    note = commands.add_parser("note")
    note.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        settings = load_settings(args.config)
        with use_settings(settings):
            return asyncio.run(run_command(args, settings))
    except (AppError, OSError, RuntimeError, ValueError) as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
