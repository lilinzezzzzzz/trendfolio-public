"""配置/OpenAPI 导出、迁移、备份和数据维护入口。"""

import argparse
import asyncio
import json
from pathlib import Path

import aiosqlite
from alembic.util import CommandError
from sqlalchemy.exc import SQLAlchemyError

from app.composition import create_hithink_service, create_services
from app.config import CONFIG_FILE, Settings, load_settings, resolve_project_path, use_settings
from app.errors import DomainError
from app.research_runtime import research_session
from app.schemas.market import CalendarInput, MarketImport
from app.schemas.portfolio import BaselineInput
from maintenance.backup import backup_database
from maintenance.dev_config import prepare_dev_config
from maintenance.doctor import run_doctor
from migrations.development import DatabaseMigrations
from migrations.operations import upgrade_database


async def run_data_command(args: argparse.Namespace, settings: Settings) -> int:
    async with research_session(settings) as session:
        services = create_services(session, settings)
        if args.command == "seed":
            payload = BaselineInput.model_validate_json(resolve_project_path(args.file).read_text())
            await services.portfolio.initialize(payload)
            output = await services.portfolio.overview()
        elif args.command == "sync":
            targets = await services.targets.list()
            symbols = args.symbols or [target["symbol"] for target in targets]
            if not symbols:
                raise DomainError("请先添加ETF研究标的")
            output = []
            failed = False
            for symbol in symbols:
                try:
                    output.append(await services.market.sync_symbol(symbol))
                except DomainError as exc:
                    failed = True
                    output.append({"symbol": symbol, "error": str(exc)})
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 1 if failed else 0
        elif args.command == "import-csv":
            payload = MarketImport.from_csv(
                resolve_project_path(args.file).read_text(encoding="utf-8-sig"), args.source
            )
            output = await services.market.replace_bars(args.symbol, payload)
        elif args.command == "calendar":
            payload = CalendarInput.model_validate_json(resolve_project_path(args.file).read_text())
            output = await services.market.save_calendar(payload)
        else:
            output = {
                "portfolio": await services.portfolio.overview(),
                "research_targets": await services.targets.list(),
                "trends": await services.reports.trends(),
            }
            if args.output:
                path = resolve_project_path(args.output)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(output, ensure_ascii=False, indent=2))
        print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Trendfolio maintenance")
    parser.add_argument("--config", type=Path, default=CONFIG_FILE)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in (
        "export-openapi",
        "export-settings",
        "export-service-settings",
        "db-upgrade",
        "db-backup",
        "db-check",
        "doctor",
    ):
        commands.add_parser(command)
    dev_config_parser = commands.add_parser("prepare-dev-config")
    dev_config_parser.add_argument("--output", type=Path, default=None)
    revision = commands.add_parser("db-revision")
    revision.add_argument("-m", "--message", required=True)
    revision.add_argument("--empty", action="store_true")
    seed = commands.add_parser("seed")
    seed.add_argument("file", type=Path)
    hithink = commands.add_parser("hithink")
    hithink.add_argument("operation", choices=("snapshot", "nav", "daily", "compare"))
    hithink.add_argument("thscode", type=str.upper)
    sync = commands.add_parser("sync")
    sync.add_argument("symbols", nargs="*")
    csv = commands.add_parser("import-csv")
    csv.add_argument("symbol")
    csv.add_argument("file", type=Path)
    csv.add_argument("--source", required=True)
    calendar = commands.add_parser("calendar")
    calendar.add_argument("file", type=Path)
    report = commands.add_parser("report")
    report.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        settings = load_settings(args.config)
        with use_settings(settings):
            if args.command == "export-settings":
                print(
                    json.dumps(settings.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
                )
            elif args.command == "export-service-settings":
                print(
                    json.dumps(
                        {
                            "config": str(settings.source_file),
                            "host": settings.service.host,
                            "port": settings.service.port,
                            "url": settings.service.health_url,
                            "log": str(settings.logging.directory / settings.logging.filename),
                            "startup_timeout": settings.service.startup_timeout_seconds,
                            "stop_timeout": settings.service.stop_timeout_seconds,
                        },
                        ensure_ascii=False,
                    )
                )
            elif args.command == "prepare-dev-config":
                print(prepare_dev_config(args.output))
            elif args.command == "hithink":
                service = create_hithink_service(settings)
                result = asyncio.run(service.query(args.operation, args.thscode))
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "doctor":
                results = run_doctor()
                for item in results:
                    marker = "OK" if item.ok else "FAIL"
                    print(f"[{marker}] {item.name}: {item.detail}")
                if any(not item.ok for item in results):
                    parser.exit(1, "Doctor check failed.\n")
            elif args.command == "db-check":
                DatabaseMigrations(settings).check()
                print(
                    "Migration check passed: base -> head and model comparison "
                    "(temporary database)."
                )
            elif args.command == "db-revision":
                migration = DatabaseMigrations(settings).create_revision(
                    args.message, empty=args.empty
                )
                if migration is None:
                    print(
                        "No schema changes detected; no revision created. "
                        "Use --empty for manual work."
                    )
                else:
                    print(
                        f"Candidate migration: {migration}. Review and test it before db-upgrade."
                    )
            elif args.command == "export-openapi":
                from app.application import create_app

                print(
                    json.dumps(
                        create_app(settings).openapi(), ensure_ascii=False, indent=2, sort_keys=True
                    )
                )
            elif args.command == "db-upgrade":
                upgrade_database(settings)
                print(f"Database schema is current: {settings.database_path}")
            elif args.command == "db-backup":
                print(asyncio.run(backup_database(settings)))
            else:
                return asyncio.run(run_data_command(args, settings))
    except (
        OSError,
        RuntimeError,
        ValueError,
        aiosqlite.Error,
        CommandError,
        SQLAlchemyError,
    ) as exc:
        parser.exit(1, f"Error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
